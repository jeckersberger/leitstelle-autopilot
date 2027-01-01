"""Reads the mission list and decides which missions are worth opening, the most urgent ones first."""
import time
from collections import Counter

from . import activity
from .capacity import set_crew
from . import mission_list, no_crew, planned, problems, recall
from .alliance_missions import JOIN_WITH, Spare, can_finish, can_give, free_helicopters, nearly_done_first, share_places, spare_vehicles, wants_to_join
from .fleet import free_by_type, free_count, load_certain_patients, load_expected_doctors, load_likely_patients, \
    load_medical_types, load_mission_credits
from .mission import Mission, merge_by_type, translate_special
from .own_use import OwnUse, at_missions
from .shortage_tracker import ShortageTracker
from .travel import Travel, too_far
from .alliance_needs import AllianceNeeds
from .capacity import capacity_needs
from .utils import BASE_URL, parse_vehicle_list, wait_for_page, wait_until

# Reads the whole mission list of the main page in one call:
# id, href, panel colour and the 'Fehlende ...' / patient texts.
READ_MISSION_LIST_JS = r"""
var starts = {};  // the visible timer is filled in too late, the page data has the start of planned missions
Array.from(document.scripts).forEach(function (s) {
    var found, pattern = /"id":(\d+),"sw_start_in":\d+,"sw_start_date":"(\d+)"/g;
    while ((found = pattern.exec(s.textContent))) { starts[found[1]] = found[2] / 1000; }
});
return Array.from(document.querySelectorAll('div.missionSideBarEntry')).filter(function (e) {
    var c = e.className || '';
    return c.indexOf('mission_alliance_distance_hide') < 0 && c.indexOf('mission_deleted') < 0
        && e.closest('[id*="missions"]') !== null;
}).map(function (e) {
    var link = e.querySelector('a.mission-alarm-button, a[href*="/missions/"]');
    var panel = e.querySelector('div[id^="mission_panel_"]');
    var missing = e.querySelector('div[id^="mission_missing_"]');
    var patients = e.querySelector('div[id^="mission_patients_"]');
    var caption = e.querySelector('[id^="mission_caption_"]');
    var list = e.closest('[id^="mission_list"]');
    var pc = panel ? panel.className : '';
    return {
        href: link ? link.href : null,
        type_id: e.getAttribute('mission_type_id'),
        position: [parseFloat(e.getAttribute('latitude')), parseFloat(e.getAttribute('longitude'))],
        alliance: !!list && list.id.indexOf('alliance') >= 0,
        planned: !!list && list.id.indexOf('sicherheitswache') >= 0,
        joined: !!e.querySelector('.glyphicon-user:not(.hidden)'),
        starts: starts[e.getAttribute('mission_id')] || null,
        name: caption ? caption.innerText.trim() : '',
        state: pc.indexOf('mission_panel_red') >= 0 ? 'red'
             : pc.indexOf('mission_panel_yellow') >= 0 ? 'yellow'
             : pc.indexOf('mission_panel_green') >= 0 ? 'green' : 'unknown',
        missing: missing ? missing.innerText.trim() : '',
        patients: patients ? patients.innerText.trim() : ''
    };
});
"""

STATE_PRIORITY = {"red": 0, "unknown": 1, "green": 2}
CREDITS_FALLBACK = 0
PAGE_MAX_AGE = 600  # seconds until the main page is loaded again: keeps the login alive and the browser small


def needs_attention(mission):
    """
    Decides from the main page alone whether opening the mission page is worth it.
    Green or yellow (vehicles on the way) without missing/patient needs -> nothing to do.
    """
    if too_far(mission):
        return False
    if wants_to_join(mission) or mission.is_handover() and not mission.alarmed:
        return True
    if planned.can_wait(mission):
        return False
    if mission.list_state in ("green", "yellow"):
        return bool(mission.list_missing) or "benötigen" in mission.list_patients
    return True


def can_complete(mission, free):
    """True if the last alarm lacked vehicles and one of them is free by now, although the others still drive."""
    return bool(free and mission.owed and not mission.alliance and mission.list_state == "yellow"
                and not planned.can_wait(mission) and any(free_count(free, ids) for ids, _ in mission.owed.values()))


def list_needs(mission):
    """{label: (ids, amount)} from the 'Fehlende Fahrzeuge' text of the main page list."""
    text = "\n".join(line for line in mission.list_missing.splitlines() if "Fahrzeug" in line)
    return merge_by_type(translate_special(parse_vehicle_list(text)))


def all_needs(mission):
    """list_needs and the missing water, people ... of the main page list."""
    return {**list_needs(mission), **capacity_needs(mission.list_missing)} if mission.list_missing else {}


FORCED_RECHECK = 300  # seconds: a skipped mission is opened again at the latest after this


def is_hopeless(mission, free, now=None, spare=None):
    """
    True if opening the mission cannot lead to an alarm right now:
    - everything it is known to need has no free, crewed vehicle in the game, or
    - the last check found nothing to send and no additional matching vehicle became free
      since then (free vehicles that are too far away are never offered on the mission page).
    Alliance missions only get what is in `spare`, so nothing to give away of all they lack is hopeless as well.
    Missions with unknown needs or patient requests are never hopeless.
    """
    if free is None or "benötigen" in mission.list_patients:
        return False
    if wants_to_join(mission) and free_count(free, JOIN_WITH):
        return False
    now = now or time.time()
    if mission.alliance and recall.beyond_fleet(list_needs(mission)):
        return True  # one vehicle is there, more would only wait
    if mission.alliance and mission.last_status == "error":
        if spare is None or not mission.list_missing:
            return False
        needs = all_needs(mission)
        return bool(needs) and not can_give(needs, spare) and not can_finish(needs, spare)
    if mission.last_status == "error" and mission.free_at_failure:
        if now - mission.failed_at >= FORCED_RECHECK:
            return False
        return all(free_count(free, ids) <= before for ids, before in mission.free_at_failure.items())
    needs = list_needs(mission) if mission.list_missing else {}
    if not needs and mission.last_status == "error":
        needs = mission.unmet
    if not needs:
        return False
    return all(free_count(free, ids) == 0 for ids, _ in needs.values())


def select_due(missions, now, batch, free=None, credits=None, spare=None):
    """
    Missions that should be opened this cycle: red first, within a colour the better paid
    ones first, then the longest waiting. The alliance gets its share of the places, in its own order
    (see nearly_done_first). Hopeless ones are left out (see is_hopeless).
    Returns (due, skipped_hopeless).
    """
    ready = [m for m in missions if m.next_check <= now]
    due, skipped = [m for m in ready if can_complete(m, free)], []
    completing = {m.id for m in due}  # each mission only once: two workers at the same one would disturb each other
    for m in ready:
        if m.id in completing or not needs_attention(m):
            continue
        (skipped if is_hopeless(m, free, spare=spare) else due).append(m)
    credits = credits or {}
    due.sort(key=lambda m: (STATE_PRIORITY.get(m.list_state, 1),
                            -credits.get(m.type_id, CREDITS_FALLBACK), m.next_check))
    helping = sorted((m for m in due if m.alliance), key=lambda m: nearly_done_first(m, spare is not None and can_finish(all_needs(m), spare)))
    return share_places([m for m in due if not m.alliance] + helping, batch), skipped


MAX_WAITING_SHOWN = 12


def waiting_missions(missions):
    """The red missions for the dashboard, longest waiting first: what they are and what they lack."""
    red = sorted((m for m in missions if m.list_state == "red" and not planned.can_wait(m)), key=lambda m: m.red_since or 0)
    return [{"id": m.id, "name": m.list_name.split(",")[0].strip(" []") or m.title or "Einsatz",
             "since": m.red_since, "missing": {label: need[1] for label, need in m.unmet.items()}}
            for m in red[:MAX_WAITING_SHOWN]]


class MissionManager:
    """Tracks all open missions by id and hands out the due ones."""
    def __init__(self, browser, api=None):
        self.browser = browser
        self.pool = None  # WorkerPool; set after login to work on several missions at once
        self.api = api  # GameApi; without it every due mission is opened (no pre-check)
        self.missions = {}  # mission id -> Mission
        self.page_loaded = 0.0
        self.stuck = problems.Stuck()
        self.shortages = ShortageTracker()
        self.alliance_needs = AllianceNeeds()
        self.fleet = None  # vehicle type -> number owned, also those without a crew
        self.credits = None
        self.medical = set()  # mission type ids, loaded together with the credits
        self.help_alliance = True  # dashboard switch: also work on missions of alliance members
        self.own_use = OwnUse()
        self.travel = Travel(api)
        self.spare = Spare()  # vehicles the alliance may get, see alliance_missions.py
        self.patients = {}  # mission type id -> certain patients, same source
        self.likely = {}  # mission type id -> patients at most, same source
        self.doctors = {}  # mission type id -> doctors to expect, same source
        self.stats = {"opened": 0, "skipped_hopeless": 0}

    def _read_list(self):
        """The open missions: from the game's data, else as shown on the main page."""
        if self.api and time.time() - self.page_loaded < PAGE_MAX_AGE:
            try:
                found = mission_list.load(self.api, self.help_alliance)
                problems.worked("Einsatzliste lesen")
                if found:  # none at all: the main page tells whether the bot is still logged in
                    return found
            except Exception as e:  # logged out, or the game has changed something
                problems.caught("Einsatzliste lesen", e)
        self.page_loaded = time.time()
        self.browser.get(BASE_URL)
        wait_for_page(self.browser)
        # the mission list is filled by JavaScript; continue as soon as entries are there
        wait_until(lambda: self.browser.execute_script(
            "return document.querySelectorAll('div.missionSideBarEntry').length"), timeout=2)
        if self.api:
            try:  # the main page may show only a part
                return mission_list.load(self.api, self.help_alliance)
            except Exception:
                pass
        return self.browser.execute_script(READ_MISSION_LIST_JS) or []

    def build_missions(self):
        """Starts tracking new missions, updates the list state of known ones and forgets finished missions."""
        entries = {}
        for entry in self._read_list():
            href = entry.get("href")
            if href and (self.help_alliance or not entry.get("alliance")):
                entries[str(href.split("/")[-1].split("?")[0])] = entry

        removed = [mid for mid in self.missions if mid not in entries]
        for mid in removed:
            del self.missions[mid]
        self.shortages.forget(removed)

        added, first_look = 0, not self.missions
        for mid, entry in entries.items():
            mission = self.missions.get(mid)
            if mission is None:
                mission = self.missions[mid] = Mission(self.browser, entry["href"])
                added += 1
            mission.list_state = entry.get("state", "unknown")
            mission.list_news(entry.get("missing", ""), entry.get("patients", ""))
            mission.type_id = entry.get("type_id")
            mission.list_name = entry.get("name") or ""
            mission.alliance = bool(entry.get("alliance"))
            mission.position = entry.get("position") if all(entry.get("position") or [None]) else None
            mission.joined = mission.joined or bool(entry.get("joined"))
            mission.starts_at = planned.start_time(entry, mission.starts_at)
            waits = planned.can_wait(mission)
            if waits:
                mission.unmet = {}  # nothing is missing yet
            if mission.list_state != "red" or waits:
                mission.red_since = None
            elif mission.red_since is None:
                mission.red_since = 0 if first_look else time.time()  # 0 = longer than the bot runs
            if mission.list_state == "yellow" or waits:
                # vehicles are on their way; the list still shows them as missing until they
                # arrive, so a yellow mission says nothing about a shortage
                self.shortages.report(mid, {})

        states = {}
        own = self.own_missions()
        self.stuck.check([m for m in own if m.list_state == "red" and not m.unmet and not all_needs(m) and not planned.can_wait(m)
                          and (not m.list_patients or "benötigen" in m.list_patients)])
        for m in own:
            state = "planned" if m.list_state == "red" and planned.can_wait(m) else m.list_state
            states[state] = states.get(state, 0) + 1
        print(f"Missions: {len(self.missions)} tracked ({states}), {added} new, {len(removed)} finished")
        self.finished_total = getattr(self, "finished_total", 0) + len(removed)
        activity.set_state(missions=states, missions_total=len(own), missions_finished=self.finished_total,
                           alliance_missions=len(self.missions) - len(own), waiting=waiting_missions(own))

    def own_missions(self):
        """The player's own missions, without those of alliance members."""
        return [m for m in self.missions.values() if not m.alliance]

    def _report_shortage(self, mission):
        """Only own missions count here, those of the alliance are measured by alliance_needs.py."""
        self.shortages.report(mission.id, {} if mission.alliance else mission.unmet)

    def process_missions(self, batch, vehicles=None):
        """Opens up to `batch` missions that need something, red ones first. vehicles: /api/vehicles if already loaded."""
        free = self._free_vehicles(vehicles)
        lf_wanted = any(set(ids) & set(JOIN_WITH) for m in self.own_missions() for ids, _ in m.unmet.values())
        for mission in self.missions.values():
            mission.may_join = not lf_wanted
        parallel = len(self.pool) if self.pool else 1
        due, skipped = select_due(list(self.missions.values()), time.time(), batch * parallel,
                                  free, self._mission_credits(), self.spare)
        helicopters = free_helicopters(free)
        for mission in due:
            mission.medical = str(mission.type_id) in self.medical
            mission.spare = self.spare
            mission.helicopters = helicopters
            mission.certain_patients = self.patients.get(str(mission.type_id), 0)
            mission.likely_patients = self.likely.get(str(mission.type_id), 0)
            mission.expected_doctors = self.doctors.get(str(mission.type_id), 0)
        for mission in skipped:  # still counts as a shortage, just not worth a page load
            if mission.list_missing and mission.list_state != "yellow":  # yellow: it may be on the way
                mission.unmet = list_needs(mission)
            self._report_shortage(mission)
        self.stats["skipped_hopeless"] += len(skipped)
        self.stats["opened"] += len(due)
        activity.set_state(efficiency=dict(self.stats))
        if skipped:
            print(f"Skipped {len(skipped)} missions: needed vehicles not free anywhere")
        if not due:
            print("No missions need attention right now")
            self._sample_shortages()
            return {}

        if self.pool:
            processed = self.pool.process(due)
        else:
            processed = [(mission, mission.process()) for mission in due]
        results = {}
        for mission, status in processed:
            results[status] = results.get(status, 0) + 1
            if status == "error" and free is not None and mission.unmet:
                mission.free_at_failure = {tuple(ids): free_count(free, ids) for ids, _ in mission.unmet.values()}
                mission.failed_at = time.time()
            else:
                mission.free_at_failure = {}
            self._report_shortage(mission)
        print(f"Processed {len(due)} missions: {results}")
        self._sample_shortages()
        return results

    def _free_vehicles(self, vehicles=None):
        """{vehicle type: number free now}, None if unknown. Also recalls stranded scarce vehicles."""
        self.spare = Spare()  # nothing for the alliance while the vehicle status is unknown
        if not self.api:
            return None
        try:
            vehicles = self.api.vehicles() if vehicles is None else vehicles
            self.fleet = Counter(v["vehicle_type"] for v in vehicles)
            set_crew(vehicles)  # crew limits per vehicle, for 'Fehlendes Personal'
            no_crew.update(vehicles)
            self.travel.update(self.missions.values(), vehicles)
            vehicles = no_crew.usable(vehicles)  # those that never leave do not count
            free = free_by_type(vehicles)
            recall.set_fleet(vehicles, free)
            own = self.own_missions()
            self.own_use.record(at_missions(vehicles, {m.id for m in own}))
            self.spare = spare_vehicles(vehicles, free, own, {m.id for m in self.missions.values() if m.alliance},
                                        self.own_use.peaks())
            recall.call_back(self.api, recall.stranded(own, list_needs, vehicles, free)
                             + recall.stuck_at_alliance(self.missions.values(), list_needs, vehicles))
            recall.call_back(self.api, recall.split_up(own, list_needs, vehicles, free),
                             "ein anderer Einsatz wird damit fertig, danach ist dieser dran")
            problems.worked("Fahrzeugstatus auswerten")
            return free
        except Exception as e:  # never block dispatching because of the pre-check
            problems.caught("Fahrzeugstatus auswerten", e)
            return None

    def _mission_credits(self):
        """{mission type: average credits}; loads the other mission data (medical, patients) along with it."""
        if self.credits is None and self.api:
            try:
                self.credits = load_mission_credits(self.api)
                self.medical = load_medical_types(self.api)
                self.patients = load_certain_patients(self.api)
                self.likely = load_likely_patients(self.api)
                self.doctors = load_expected_doctors(self.api)
            except Exception as e:
                problems.caught("Einsatzdaten laden", e, step=False)
                self.credits = {}
        return self.credits

    def _sample_shortages(self):
        """Takes one shortage sample and passes the numbers to the dashboard."""
        current = self.shortages.sample()
        self.shortages.save()
        helping = [m for m in self.missions.values() if m.alliance] if self.help_alliance else []
        self.alliance_needs.sample([list_needs(m) for m in helping if m.list_state == "red" and m.list_missing
                                    and not planned.can_wait(m)], self.fleet)
        activity.set_state(
            shortages_now={label: amount for label, (_, amount) in current.items()},
            shortages_peak={label: amount for label, (_, amount) in self.shortages.peaks().items()},
            shortages_demand={label: amount for label, (_, amount) in self.shortages.demand().items()},
            shortages_alliance={label: amount for label, (_, amount) in self.alliance_needs.demand().items()},
        )
