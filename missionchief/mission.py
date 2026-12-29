"""
One mission: read its page, work out what is missing and alarm exactly that.

What a mission title needs is learned, so the help page is not read every time. data/missions_history.json is the
starting knowledge; every player builds an own list from it (runtime/missions_learned.json). The game changes, so
each entry is read again from the help page after MAX_AGE.
"""
import json
import random
import threading
import time

from selenium.common.exceptions import NoSuchElementException
from selenium.webdriver.common.by import By

from . import activity
from .alerts import alerts
from .alliance_missions import limit_to_spare
from .capacity import capacity_needs, unknown_people
from .mission_info import findInfo
from .recall import out_of_reach
from .paths import LEARNED_MISSIONS_FILE, MISSIONS_HISTORY_FILE
from .vehicle_manager import VehicleManager
from .utils import BASE_URL, dispatch, parse_vehicle_list, wait_for_page, wait_until

HISTORY_FILE = LEARNED_MISSIONS_FILE
BASE_HISTORY_FILE = MISSIONS_HISTORY_FILE
MAX_AGE = 30 * 86400  # seconds until the needs of a mission title are read again
PATIENT_VEHICLES = {"RTW", "NEF", "RTH", "KdoW-OrgL", "KdoW-LNA"}
# Used when the mission help page lists no vehicles - that happens for
# Rettungsdienst missions, whose patients only show up after arrival.
DEFAULT_REQUIREMENTS = {"RTW": 1}

# 'Gefangene sollen abtransportiert werden' -> one prisoner vehicle per check (GefKw, else FuStW)
PRISONER_LABEL = "Gefangenentransport"

# Non-vehicle requirements from 'Fehlende ...' texts, converted to Löschfahrzeuge
LF_LABEL = "Löschfahrzeug (LF)"
PERSONNEL_PER_LF = 9
WATER_PER_LF = 2000  # litres

# Missions that always need exactly one specific vehicle type
SINGLE_VEHICLE_MISSIONS = {
    "KRANKENTRANSPORT": ("KTW", [38]),
    "INTENSIVVERLEGUNG": ("ITW", [97]),
}

MAX_FIRST_RTW = 10  # sent with the first alarm; more only when the patients ask
MAX_FIRST_NEF = 5
LNA_FROM, ORGL_FROM = 5, 10  # patients from which the game asks for these two
# Seconds until a mission is looked at again, by result of the last check
RECHECK_AFTER = {"sent": 20, "waiting": 30, "done": 90, "error": 60}

vehicle_manager = VehicleManager()
_history_lock = threading.Lock()  # several browsers may learn at the same time


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def load_history():
    """The player's own list: {mission title: {"checked": time of the help page, "needs": {vehicle: amount}}}."""
    return _read_json(HISTORY_FILE)


def _plain_amounts(entry):
    """Old entries stored {'amount': 5, 'ids': [...]} per vehicle; everything else expects the number."""
    amounts = {k: v.get("amount") if isinstance(v, dict) else v for k, v in entry.items()}
    return {k: v for k, v in amounts.items() if isinstance(v, int)}


def save_history(history):
    with open(HISTORY_FILE, "w", encoding="utf-8") as file:
        json.dump(history, file, indent=4, ensure_ascii=False)


def _entry(history, title):
    """
    Entry of the title in the own list. A title met for the first time starts with the knowledge that came with
    the bot, at a random age: otherwise all of them would have to be read again on the same day.
    """
    if title not in history:
        base = _plain_amounts(_read_json(BASE_HISTORY_FILE).get(title, {}))
        history[title] = {"checked": time.time() - random.uniform(0, MAX_AGE) if base else 0, "needs": base}
    return history[title]


def known_needs(title):
    """({vehicle: amount}, True if they are recent enough) for a mission title; ({}, False) if unknown."""
    with _history_lock:
        history = load_history()
        is_new = title not in history
        entry = _entry(history, title)
        if is_new and entry["needs"]:
            save_history(history)
    return dict(entry["needs"]), time.time() - entry["checked"] < MAX_AGE


def _without_patients(requirements):
    return {k: v for k, v in requirements.items() if k not in PATIENT_VEHICLES and v > 0}


def learn_requirements(title, requirements):
    """The game asked for these vehicles: raises the stored amounts where more was needed."""
    learned = _without_patients(requirements)
    if not learned:
        return
    with _history_lock:
        history = load_history()
        needs = _entry(history, title)["needs"]
        raised = {k: v for k, v in learned.items() if v > needs.get(k, 0)}
        if raised:
            needs.update(raised)
            save_history(history)


def replace_requirements(title, requirements):
    """The help page was read: its current amounts take the place of the old ones, lower ones too."""
    with _history_lock:
        history = load_history()
        history[title] = {"checked": time.time(), "needs": _without_patients(requirements)}
        save_history(history)


def translate_special(needs):
    """Turns personnel ('Feuerwehrleute') and water ('l. Wasser') needs into Löschfahrzeuge."""
    result = {}
    for name, amount in needs.items():
        if "Feuerwehrleute" in name:
            name, amount = LF_LABEL, -(-amount // PERSONNEL_PER_LF)
        elif "Wasser" in name and name.strip().startswith("l"):
            name, amount = LF_LABEL, -(-amount // WATER_PER_LF)
        result[name] = max(result.get(name, 0), amount)
    return result


def merge_by_type(needs):
    """
    Maps vehicle names to type ids. Different spellings of the same vehicle
    ('Löschfahrzeug (LF)', 'Löschfahrzeuge') resolve to the same ids and are
    merged with the maximum amount instead of being added up.
    """
    wanted = {}
    label_for = {}
    for vehicle, amount in needs.items():
        ids = vehicle_manager.getID(vehicle)
        if not ids:
            continue
        key = tuple(sorted(ids))
        if key in label_for:
            label = label_for[key]
            wanted[label] = (ids, max(wanted[label][1], amount))
        else:
            label_for[key] = vehicle
            wanted[vehicle] = (ids, amount)
    return wanted


_reported_unknown = set()  # each unknown vehicle or kind of personnel is reported once per start

PRISONERS_TEXT = "Gefangene sollen abtransportiert werden"
# first green cell button per vehicle; '/-1' = release the prisoners (never wanted)
PRISONER_LINKS_JS = """
var first = {};
document.querySelectorAll('a.btn-success').forEach(function (a) {
    var m = (a.getAttribute('href') || '').match(/^\\/vehicles\\/(\\d+)\\/gefangener\\/(\\d+)/);
    if (m && !first[m[1]]) { first[m[1]] = a.getAttribute('href'); }
});
return Object.keys(first).map(function (k) { return first[k]; });
"""
FETCH_OK_JS = """
var done = arguments[arguments.length - 1];
fetch(arguments[0], {credentials: 'same-origin'}).then(function (r) { done(r.ok); }).catch(function () { done(false); });
"""


class Mission:
    """
    One mission, identified by its ID. All state lives in memory per ID, so
    two missions with the same title never share or overwrite each other.
    """

    def __init__(self, browser, href):
        self.browser = browser
        self.href = href
        self.id = str(href.split("/")[-1].split("?")[0])
        self.title = None
        self.alarmed = False      # first alert done
        self.next_check = 0.0     # timestamp, see RECHECK_AFTER
        self.last_status = None
        # state from the main page mission list (set by MissionManager.build_missions)
        self.list_state = "unknown"
        self.list_missing = ""
        self.list_patients = ""
        self.type_id = None
        self.list_name = ""
        self.alliance = False     # mission of another alliance member
        self.spare = {}           # {type id: vehicles the alliance may get}, set before process()
        self.red_since = None     # when the mission list first showed it red (for the dashboard)
        self.medical = False      # ambulance mission without other vehicles (from the game's mission data)
        self.certain_patients = 0  # patients this mission type has for sure (same source)
        self.expected_doctors = 0  # emergency doctors to expect for them (same source)
        # {type ids: free vehicles in the game} when the last check could send nothing
        self.free_at_failure = {}
        self.failed_at = 0.0
        # {label: (ids, amount)} that could not be sent at the last check (for ShortageTracker)
        self.unmet = {}
        # the part of the last alarm that found no free vehicle; sent as soon as one is free
        self.owed = {}

    # ---------- page reading ----------

    def _open(self):
        self.browser.get(f"{BASE_URL}/missions/{self.id}")
        wait_for_page(self.browser)

    def _exists(self, element_id):
        return bool(self.browser.find_elements(By.ID, element_id))

    def _read_title(self):
        try:
            return self.browser.find_element(By.ID, "missionH1").text.strip()
        except NoSuchElementException:
            return None

    def _read_missing(self):
        """Vehicles the game reports as still missing ('Fehlende Fahrzeuge')."""
        elements = self.browser.find_elements(By.CSS_SELECTOR, "div[data-requirement-type='vehicles']")
        if elements:
            text = "\n".join(e.text for e in elements if e.text)
        else:  # fallback: only the vehicle lines, not 'Fehlendes Personal' etc.
            raw = "\n".join(e.text for e in self.browser.find_elements(By.ID, "missing_text") if e.text)
            text = "\n".join(line for line in raw.splitlines() if "Fahrzeug" in line)
        missing = parse_vehicle_list(text)
        # the prisoner notice is not part of the vehicle requirement block
        full_text = "\n".join(e.text for e in self.browser.find_elements(By.ID, "missing_text") if e.text)
        if "Gefangene sollen abtransportiert werden" in full_text:
            missing[PRISONER_LABEL] = max(missing.get(PRISONER_LABEL, 0), 1)
        return missing, bool(elements)

    def _read_capacity(self):
        """Water, crew, foam, pumps ... from 'Uns fehlt' / 'Fehlendes Personal' (see capacity.py)."""
        text = "\n".join(e.text for e in self.browser.find_elements(By.ID, "missing_text") if e.text)
        self._report_unknown(unknown_people(text))
        return capacity_needs(text) if text else {}

    def _report_unknown(self, names):
        """What the game asks for and the bot cannot match goes to the dashboard, else the mission just stays red."""
        for name in set(names) - _reported_unknown:
            _reported_unknown.add(name)
            activity.log("error", f"Das Spiel verlangt etwas, das der Bot noch nicht kennt: {name} ({self.title})", mission=self.id)

    def _patient_count(self):
        return len(self.browser.find_elements(By.CSS_SELECTOR, ".mission_patient"))

    def _known_requirements(self):
        """Requirements for the first alert: learned history, else the mission help page."""
        if self.medical:  # another mission with the same title may need other vehicles - ignore its history
            return dict(DEFAULT_REQUIREMENTS)
        # Patient vehicles come from the live patient alerts, not from the list. But patients only ask for
        # something once a vehicle is there, so a purely medical mission still needs an RTW.
        known, recent = known_needs(self.title)
        if known and recent:
            return _without_patients(known) or dict(DEFAULT_REQUIREMENTS)
        try:
            requirements = findInfo(self.browser, href=f"{BASE_URL}/missions/{self.id}")
        except Exception as e:
            print(f"   could not read mission help: {e}")
            requirements = {}
        finally:
            self._open()  # findInfo navigates away from the mission page
        if requirements:
            replace_requirements(self.title, requirements)
            return requirements
        return known or dict(DEFAULT_REQUIREMENTS)

    # ---------- main logic ----------

    def process(self):
        """
        Looks at the mission once and alerts what is needed.
        Returns 'sent', 'waiting' (vehicles on the way), 'done' or 'error'.
        """
        try:
            status = self._process()
        except Exception as e:
            print(f"   error on mission {self.title or self.id}: {e}")
            status = "error"
        self.last_status = status
        self.next_check = time.time() + RECHECK_AFTER[status]
        return status

    def _collect_event_item(self):
        """Clicks the seasonal event item (Ostereier, Weihnachts-Objekte ...) if the mission page shows one."""
        for link in self.browser.find_elements(By.XPATH, "//a[contains(@id, 'easter-egg-link')]"):
            try:
                self.browser.execute_script("arguments[0].click();", link)
                print("   event item collected")
                activity.log("event_item", f"Event-Objekt eingesammelt: {self.title or self.id}", mission=self.id)
                time.sleep(0.5)
                self._open()  # the click may change the page
                return True
            except Exception as e:
                print(f"   could not collect event item: {e}")
        return False

    def _transport_prisoners(self):
        """
        'Gefangene sollen abtransportiert werden': the police cars at the scene get cell buttons
        (filled in by the page's JavaScript). Per car the first green button = nearest free cell.
        """
        if PRISONERS_TEXT not in (self.browser.page_source or ""):
            return 0
        wait_until(lambda: self.browser.execute_script(PRISONER_LINKS_JS), timeout=4)
        hrefs = self.browser.execute_script(PRISONER_LINKS_JS) or []
        sent = 0
        for href in hrefs:
            response = self.browser.execute_async_script(FETCH_OK_JS, href)
            sent += 1 if response else 0
        if sent:
            print(f"   prisoners: {sent} car(s) sent to a cell")
            activity.log("sprechwunsch", f"{self.title or self.id}: {sent}x Gefangene in Zelle", mission=self.id)
            self._open()  # page changed
        return sent

    def _process(self):
        """One check of the mission page: decides what is needed now and alarms it. Same results as process()."""
        self._open()
        self._collect_event_item()
        try:
            self._transport_prisoners()
        except Exception as e:  # never block the normal mission handling
            print(f"   prisoner transport failed: {e}")
        self.title = self._read_title() or self.title
        if not self.title:
            print(f"   mission {self.id} not found (probably finished)")
            self.unmet = {}
            return "done"

        driving = self._exists("mission_vehicle_driving")
        at_scene = self._exists("mission_vehicle_at_mission") or self._exists("h2_vehicles_at_mission")
        print(f" --- {self.title} ({self.id}) driving={driving} at_scene={at_scene}")

        # Never stack alerts while vehicles are still on their way, only complete the last one
        if driving:
            self.unmet = {}  # vehicles are on their way; the next check shows what is still missing
            return self._send_owed()
        self.owed = {}  # everybody arrived: the page itself says what is missing now

        single = next((v for k, v in SINGLE_VEHICLE_MISSIONS.items() if k in self.title.upper()), None)
        if single:
            # still red with nobody on the way: the vehicle never left, so alarm another one
            if at_scene or (self.alarmed and self.list_state != "red"):
                self.unmet = {}
                return "done"
            label, ids = single
            wanted = {label: (ids, 1)}
            possible = limit_to_spare(wanted, self.spare) if self.alliance else wanted
            return self._after_dispatch(wanted, dispatch(self.browser, possible))

        missing, has_missing_box = self._read_missing()
        patients = alerts(self.browser)

        if missing:
            learn_requirements(self.title, missing)
            self._report_unknown([n for n in missing if n not in _reported_unknown and not vehicle_manager.getID(n)])
            needs = missing
        elif not at_scene and not self.alarmed:
            needs = self._known_requirements()
            if self.medical:  # one ambulance per patient, each takes only one along
                needs["RTW"] = max(needs.get("RTW", 0), self._patient_count())
            elif self.certain_patients and not any("Berg" in k for k in needs):  # mountain rescue brings them down
                # the game shows them only once a vehicle is there; an ambulance sent then arrives much later
                for vehicle, amount in self._first_medical_needs().items():
                    needs[vehicle] = max(needs.get(vehicle, 0), amount)
        elif not at_scene and self._patient_count() and "Bergrettungsfahrzeug" not in patients:
            # the ambulance left with one patient, the others only ask again once a vehicle is there
            needs = {"RTW": self._patient_count()}
        elif not at_scene and not patients and self.list_state == "red":
            # alerted, but nobody is on the way or there (vehicle recalled, alarm lost): start again
            needs = self._known_requirements()
        else:
            needs = {}

        for vehicle, amount in patients.items():
            needs[vehicle] = max(needs.get(vehicle, 0), amount)
        extra = self._read_capacity()  # also when only litres/crew are missing (no vehicle line)

        if not needs and not extra:
            self.unmet = {}
            return "done"

        wanted = merge_by_type(translate_special(needs)) if needs else {}
        if not wanted and not extra:
            print(f"   no known vehicle types for {needs}")
            return "error"

        print(f"   needs: { {k: v for k, (_, v) in wanted.items()} }"
              + (f" + { {k: v[1] for k, v in extra.items()} }" if extra else ""))
        # more than the player owns: the vehicle would only wait there and be missing elsewhere
        possible = {k: v for k, v in wanted.items() if not out_of_reach(*v)}
        for label in wanted.keys() - possible.keys():
            print(f"   {label}: needs {wanted[label][1]}, more than the fleet has - not sent")
        if self.alliance:
            possible, extra = limit_to_spare({**wanted, **extra}, self.spare), {}
        # capacity needs are sent too, but not counted as vehicle shortages (litres are no vehicles)
        return self._after_dispatch(wanted, dispatch(self.browser, {**possible, **extra}))

    def _first_medical_needs(self):
        """What the certain patients will ask for, known before the first vehicle is there."""
        count = self.certain_patients
        needs = {"RTW": min(count, MAX_FIRST_RTW), "NEF": min(self.expected_doctors, MAX_FIRST_NEF),
                 "KdoW-LNA": int(count >= LNA_FROM), "KdoW-OrgL": int(count >= ORGL_FROM)}
        return {vehicle: amount for vehicle, amount in needs.items() if amount}

    def _send_owed(self):
        """Sends what the last alarm could not get, while the others are still driving. 'sent' or 'waiting'."""
        if not self.owed or self.alliance:
            return "waiting"
        print(f"   still owed: { {k: v for k, (_, v) in self.owed.items()} }")
        status = self._after_dispatch(self.owed, dispatch(self.browser, self.owed))
        self.unmet = {}  # not a shortage yet, the mission is being worked on
        return "sent" if status == "sent" else "waiting"

    def _after_dispatch(self, wanted, sent):
        """Records what could not be sent (for the shortage statistics) and logs the alarm."""
        self.unmet = {label: (ids, amount - sent.get(label, 0)) for label, (ids, amount) in wanted.items()
                      if amount - sent.get(label, 0) > 0}
        self.owed = dict(self.unmet)
        total = sum(sent.values())
        if total:
            self.alarmed = True
            sent_now = {k: v for k, v in sent.items() if v}
            print(f"   sent: {sent_now}")
            activity.log("alarm", f"{'Verband: ' if self.alliance else ''}{self.title}: " + ", ".join(f"{v}x {k}" for k, v in sent_now.items()),
                         mission=self.id, sent=sent_now,
                         missing={k: v for k, (_, v) in self.unmet.items()})
            return "sent"
        print("   no matching vehicles available right now")
        return "error"

    def __repr__(self):
        return f"<Mission: Id@{self.id} {self.title}>"
