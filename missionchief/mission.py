"""
One mission: read its page, work out what is missing and alarm exactly that.

What a mission title needs is learned, so the help page is not read every time. data/missions_history.json is the
starting knowledge; every player builds an own list from it (runtime/missions_learned.json). The game changes, so
each entry is read again from the help page after MAX_AGE.
"""
import json
import random
import threading
import re
import time

from selenium.common.exceptions import NoSuchElementException
from selenium.webdriver.common.by import By

from . import activity, prisoners, problems, unknown
from .alerts import alerts
from .alliance_missions import AT_SCENE, DRIVING, JOIN_WITH, Spare, give, limit_to_spare, types_on_page, wants_to_join, \
    without_coming
from .capacity import capacity_needs
from .mission_info import findInfo
from .needs import merge_by_type, translate_special, vehicle_manager
from .recall import beyond_fleet, most_for_one, out_of_reach, together
from .paths import LEARNED_MISSIONS_FILE, MISSIONS_HISTORY_FILE
from .vehicle_manager import SUBSTITUTES
from .utils import BASE_URL, NeedsChrome, dispatch, parse_vehicle_list, wait_for_page

HISTORY_FILE = LEARNED_MISSIONS_FILE
BASE_HISTORY_FILE = MISSIONS_HISTORY_FILE
MAX_AGE = 30 * 86400  # seconds until the needs of a mission title are read again
# The list that came with the bot until 2.16.3 asked far too much for these: what players took over is read again once
WRONG_TITLES, WRONG_BEFORE = {"KLEINE ÖLSPUR", "FASSADENBRAND"}, 1798718400
PATIENT_VEHICLES = {"RTW", "NEF", "RTH", "KdoW-OrgL", "KdoW-LNA"}
# Used when the mission help page lists no vehicles - that happens for
# Rettungsdienst missions, whose patients only show up after arrival.
DEFAULT_REQUIREMENTS = {"RTW": 1}

# 'Gefangene sollen abtransportiert werden' -> one vehicle per prisoner (GefKw, else FuStW), see prisoners.py
PRISONER_LABEL = "Gefangenentransport"

# Missions that always need exactly one vehicle of these types; more are bought of the first one
SINGLE_VEHICLE_MISSIONS = {
    "KRANKENTRANSPORT": ("KTW", [38]),
    "INTENSIVVERLEGUNG": ("ITW", [97, 193]),  # the helicopter ITH may replace the ITW
}

HANDOVER = "ÜBERGABEORT"  # mountain rescue brings the patient there, the ambulance has to come from us
MAX_FIRST_RTW = 30  # sent with the first alarm; more only when the patients ask
MAX_FIRST_NEF = 10
PATIENTS_PER_NEF = 4  # guess for patients of missions the game publishes no data for
LNA_FROM, ORGL_FROM = 5, 10  # patients from which the game asks for these two
# Mass casualty missions get rescue helicopters on top of what is asked for: one per 5 patients
MASS_CASUALTY_FROM = 5
MAX_EXTRA_RTH = 3
RTH_LABEL = "RTH (MANV)"
# Seconds until a mission is looked at again, by result of the last check
RECHECK_AFTER = {"sent": 20, "waiting": 30, "done": 90, "error": 60}
CONFIRM_AFTER = 3      # second look at something missing while others drive, see _still_missing
NEWS_AFTER = 5         # the mission list shows other needs than before: at least this long after the last look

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
        if title in WRONG_TITLES and history.get(title, {}).get("checked", WRONG_BEFORE) < WRONG_BEFORE:
            return {}, False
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


# the page joins its lists without a line break: "1 GW-WaldbrandUns fehlt: 200 l. Wasser"
_NEXT_LIST = re.compile(r"(?<=[^\n])(?=Fehlende Fahrzeuge:|Fehlendes Personal:|Uns fehlt:)")


class Mission:
    """
    One mission, identified by its ID. All state lives in memory per ID, so
    two missions with the same title never share or overwrite each other.
    """
    position = km = max_km = None  # (lat, lng), distance and limit, see travel.py

    def __init__(self, browser, href):
        self.browser = browser
        self.href = href
        self.id = str(href.split("/")[-1].split("?")[0])
        self.title = None
        self.alarmed = False      # first alert done
        self.next_check = 0.0     # timestamp, see RECHECK_AFTER
        self.last_status = None
        # state from the main page mission list (set by MissionManager.build_missions)
        self.checked_at = 0.0
        self.list_state = "unknown"
        self.list_missing = ""
        self.list_patients = ""
        self.type_id = None
        self.list_name = ""
        self.alliance = False     # mission of another alliance member
        self.joined = False       # the player has a vehicle there (alliance missions only)
        self.may_join = True      # False while own missions wait for a fire engine
        self.spare = Spare()      # {type id: vehicles the alliance may get}, set before process()
        self.helicopters = Spare()  # {type id: rescue helicopters free for mass casualty missions}, shared
        self.rth_sent = 0
        self.starts_at = None     # planned missions only, see planned.py
        self.red_since = None     # when the mission list first showed it red (for the dashboard)
        self.medical = False      # ambulance mission without other vehicles (from the game's mission data)
        self.certain_patients = 0  # patients this mission type has for sure (same source)
        self.likely_patients = 0  # patients it may have at most (same source)
        self.seen_missing = {}    # {label: amount} still missing at the last check while others were driving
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
            missing[PRISONER_LABEL] = prisoners.cars_needed(
                self.browser, vehicle_manager.getID(PRISONER_LABEL), self.helicopters.free)
        return missing, bool(elements)

    def _read_capacity(self):
        """Water, crew, foam, pumps ... from 'Uns fehlt' / 'Fehlendes Personal' (see capacity.py)."""
        text = "\n".join(e.text for e in self.browser.find_elements(By.ID, "missing_text") if e.text)
        unknown.report(unknown.in_missing_text(text, vehicle_manager.getID), self.title, mission=self.id)
        return capacity_needs(text) if text else {}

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
        except NeedsChrome:
            raise
        except Exception as e:
            problems.caught("Einsatzhilfe lesen", e, step=False, mission=self.id, title=self.title)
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
        Returns 'sent', 'waiting' (vehicles on the way), 'done' or 'error'; NeedsChrome if it has to be done in the browser.
        """
        try:
            status = self._process()
        except NeedsChrome:
            raise
        except Exception as e:
            problems.caught("Einsatz bearbeiten", e, step=False, mission=self.id, title=self.title or self.list_name)
            status = "error"
        self.last_status = status
        self.checked_at = time.time()
        self.next_check = self.checked_at + (CONFIRM_AFTER if self.seen_missing else RECHECK_AFTER[status])
        return status

    def list_news(self, missing, patients):
        """Takes over the needs shown in the mission list; new ones are looked at soon instead of at the next check."""
        missing = _NEXT_LIST.sub("\n", missing)
        changed = (missing, patients) != (self.list_missing, self.list_patients)
        self.list_missing, self.list_patients = missing, patients
        if changed and (missing or "benötigen" in patients):
            self.next_check = min(self.next_check, self.checked_at + NEWS_AFTER)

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
                problems.caught("Event-Objekt einsammeln", e, step=False, mission=self.id)
        return False

    def _transport_prisoners(self):
        """Sends the police cars at the scene to their cells; returns their number."""
        sent = prisoners.transport(self.browser, self.title or self.id, self.id)
        if sent:
            self._open()  # page changed
        return sent

    def _process(self):
        """One check of the mission page: decides what is needed now and alarms it. Same results as process()."""
        self._open()
        self._collect_event_item()
        try:
            self._transport_prisoners()
        except Exception as e:  # never block the normal mission handling
            problems.caught("Gefangenentransport", e, step=False, mission=self.id)
        self.title = self._read_title() or self.title
        if not self.title:
            print(f"   mission {self.id} not found (probably finished)")
            self.unmet = {}
            return "done"

        driving = self._exists("mission_vehicle_driving")
        at_scene = self._exists("mission_vehicle_at_mission") or self._exists("h2_vehicles_at_mission")
        print(f" --- {self.title} ({self.id}) driving={driving} at_scene={at_scene}")

        if self.is_handover() and not self.alarmed:  # do not wait until the patient is there and asks
            self.unmet = {}
            wanted = {"RTW": ([28], max(1, self._patient_count()))}
            return self._after_dispatch(wanted, self._dispatch(wanted))

        # Never stack alerts: while vehicles are on their way, only what they do not bring along is sent (below).
        # Before the first one is there the page does not say what is missing, so complete the last alarm.
        coming = types_on_page(self.browser, DRIVING) if driving else {}
        if not driving:
            self.seen_missing = {}
        elif not at_scene and not self.alliance:
            self.unmet = {}  # vehicles are on their way; the next check shows what is still missing
            status = self._send_owed()
            if status == "sent" or not alerts(self.browser):  # patients others left behind may ask already
                return status
        self.owed = {}  # everybody arrived: the page itself says what is missing now

        single = next((v for k, v in SINGLE_VEHICLE_MISSIONS.items() if k in self.title.upper()), None)
        if single:
            self.joined = True  # a transport takes this one vehicle, nothing to join
            # still red with nobody on the way: the vehicle never left, so alarm another one
            if driving or at_scene or (self.alarmed and self.list_state != "red"):
                self.unmet = {}
                return "done"
            label, ids = single
            wanted = {label: (ids, 1)}
            possible = give(wanted, self.spare) if self.alliance else wanted
            return self._after_dispatch(wanted, self._dispatch(possible))

        missing, has_missing_box = self._read_missing()
        patients = alerts(self.browser)

        if missing:
            learn_requirements(self.title, {k: 1 if k == PRISONER_LABEL else v for k, v in missing.items()})
            needs = missing
        elif not at_scene and not self.alarmed:
            needs = self._known_requirements()
            if not any("Berg" in k for k in needs):  # mountain rescue brings them down
                # patients ask only once a vehicle is there; an ambulance sent then arrives much later
                for vehicle, amount in self._first_medical_needs().items():
                    needs[vehicle] = max(needs.get(vehicle, 0), amount)
        elif not at_scene and self._patient_count() and "Bergrettungsfahrzeug" not in patients:
            # the ambulance left with one patient, the others only ask again once a vehicle is there
            needs = {"RTW": self._patient_count()}
        elif not at_scene and not driving and not patients and self.list_state == "red":
            # alerted, but nobody is on the way or there (vehicle recalled, alarm lost): start again
            needs = self._known_requirements()
        else:
            needs = {}

        for vehicle, amount in patients.items():
            needs[vehicle] = max(needs.get(vehicle, 0), amount)
        expected = {} if at_scene or driving or self.alarmed else self._likely_leaders(needs)
        extra = dict(self._read_capacity())  # also when only litres/crew are missing (no vehicle line)

        if not needs and not extra:
            self.unmet = {}
            return self._join("done")

        wanted = merge_by_type(translate_special(needs)) if needs else {}
        if driving and (wanted or extra):
            self.unmet = {}
            wanted, extra = without_coming(wanted, coming), without_coming(extra, coming)
            if not wanted and not extra:
                print("   everything is on the way")
                self.seen_missing = {}
                return self._join("waiting" if PRISONER_LABEL in needs else "done")  # to a cell soon after arrival
            wanted, extra = self._still_missing(wanted, extra)
            if not wanted and not extra:
                return self._join("waiting")
        if not wanted and not extra:
            print(f"   no known vehicle types for {needs}")
            return self._join("error")

        for label in PATIENT_VEHICLES & wanted.keys():  # one mission never gets all of them
            ids, amount = wanted[label]
            wanted[label] = (ids, most_for_one(ids, amount, self.helicopters.free))
        extra.update(expected)  # not counted as a shortage: they may turn out not to be needed

        print(f"   needs: { {k: v for k, (_, v) in wanted.items()} }"
              + (f" + { {k: v[1] for k, v in extra.items()} }" if extra else ""))
        # more than the player owns: the vehicle would only wait there and be missing elsewhere
        possible = {k: v for k, v in wanted.items() if not out_of_reach(*v)}
        for label in wanted.keys() - possible.keys():
            print(f"   {label}: needs {wanted[label][1]}, more than the fleet has - not sent")
        extra.update(self._extra_helicopters(needs))
        if self.alliance:
            if beyond_fleet({k: v for k, v in wanted.items() if k not in PATIENT_VEHICLES}):  # nobody waits there for days
                possible, extra = {k: v for k, v in wanted.items() if k in PATIENT_VEHICLES}, {}
            else:
                possible = {**wanted, **extra}
            possible, extra = give(possible, self.spare), {}
        elif at_scene:  # the first alarm goes out in any case
            patients_first = {k: v for k, v in possible.items() if k in PATIENT_VEHICLES}
            possible = {**together({k: v for k, v in possible.items() if k not in PATIENT_VEHICLES}), **patients_first}
        # capacity needs are sent too, but not counted as vehicle shortages (litres are no vehicles)
        status = self._after_dispatch(wanted, self._dispatch({**possible, **extra}))
        if driving:
            self.unmet = {}  # not a shortage yet, the mission is being worked on
            status = "sent" if status == "sent" else "waiting"
        return self._join(status)

    def _dispatch(self, wanted):
        if self.alliance and self.max_km is not None:
            return dispatch(self.browser, wanted, self.max_km)
        return dispatch(self.browser, wanted)

    def _still_missing(self, *needs):
        """
        What was missing at the last check as well. A vehicle that just left or arrived may be in neither the
        list of driving ones nor taken off what is missing, and would be sent twice.
        """
        seen = self.seen_missing
        self.seen_missing = {label: spec[1] for part in needs for label, spec in part.items() if label not in seen}
        return [{label: (ids, min(amount, seen[label]), *weight) for label, (ids, amount, *weight) in part.items()
                 if label in seen} for part in needs]

    def is_handover(self):
        return not self.alliance and HANDOVER in (self.title or self.list_name).upper()

    def _join(self, status):
        """Sends the nearest fire engine to an alliance mission the player has no part in yet; else `status` stays."""
        if status == "sent" or not wants_to_join(self):
            return status
        if not self._dispatch({"LF": (JOIN_WITH, 1, lambda type_id, vehicle_id: 1)})["LF"]:
            return status
        self.joined = True
        print("   joined with one fire engine")
        activity.log("alarm", f"Verband: {self.title}: 1x LF (Beteiligung)", mission=self.id, sent={"LF": 1}, missing={})
        return "sent"

    def _first_medical_needs(self):
        """What the certain patients and those already on the page will ask for once a vehicle is there."""
        seen = self._patient_count()
        count = max(self.certain_patients, seen)
        doctors = max(self.expected_doctors, seen // PATIENTS_PER_NEF if seen > self.certain_patients else 0)
        needs = {"RTW": min(count, MAX_FIRST_RTW), "NEF": min(doctors, MAX_FIRST_NEF),
                 "KdoW-LNA": int(count >= LNA_FROM), "KdoW-OrgL": int(count >= ORGL_FROM)}
        return {vehicle: amount for vehicle, amount in needs.items() if amount}

    def _extra_helicopters(self, needs):
        """{label: (ids, amount)} of helicopters to add while patients of a mass casualty mission need help."""
        count = max(self.certain_patients, self._patient_count())
        if count < MASS_CASUALTY_FROM or not PATIENT_VEHICLES & needs.keys():
            return {}
        amount = min(count // MASS_CASUALTY_FROM, MAX_EXTRA_RTH) - needs.get("RTH", 0)
        there = types_on_page(self.browser, DRIVING, AT_SCENE) if amount > 0 else {}
        amount -= max(self.rth_sent, sum(there.get(i, 0) for i in SUBSTITUTES["RTH"]))
        return limit_to_spare({RTH_LABEL: (SUBSTITUTES["RTH"], amount)}, self.helicopters) if amount > 0 else {}

    def _likely_leaders(self, needs):
        """LNA/OrgL for the first alarm if there may be so many patients; asked for later they come far too late."""
        if any("Berg" in k for k in needs):
            return {}
        return {label: (vehicle_manager.getID(label), 1) for label, limit in
                (("KdoW-LNA", LNA_FROM), ("KdoW-OrgL", ORGL_FROM)) if self.likely_patients >= limit and label not in needs}

    def _send_owed(self):
        """Sends what the last alarm could not get, while the others are still driving. 'sent' or 'waiting'."""
        if not self.owed or self.alliance:
            return "waiting"
        print(f"   still owed: { {k: v for k, (_, v) in self.owed.items()} }")
        status = self._after_dispatch(self.owed, self._dispatch(self.owed))
        self.unmet = {}  # not a shortage yet, the mission is being worked on
        return "sent" if status == "sent" else "waiting"

    def _after_dispatch(self, wanted, sent):
        """Records what could not be sent (for the shortage statistics) and logs the alarm."""
        self.unmet = {label: (ids, amount - sent.get(label, 0)) for label, (ids, amount) in wanted.items()
                      if amount - sent.get(label, 0) > 0}
        self.owed = dict(self.unmet)
        total = sum(sent.values())
        self.rth_sent += sent.get(RTH_LABEL, 0) + sent.get("RTH", 0)
        if total:
            self.alarmed = self.joined = True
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
