"""
Trains personnel for the vehicles that are actually short, expands classrooms,
builds schools when all classrooms are taken and starts hiring where crews are missing.

Demand source: ShortageTracker peaks (vehicles that could not be sent).
Every spending action keeps `reserve` credits untouched. With dry_run=True nothing is
bought or started - the planned actions are only written to the activity log.
"""
import json
import math
import re
import time

from . import activity, alliance_courses, area_map, balance, build_zone, building_share, course_fill, first_stations, placement, vehicle_data
from .alliance_needs import with_own
from .classroom_fill import ClassroomFill
from .fleet import crew_needed, unserved_demand
from .hospital_upgrades import HospitalUpgrades
from .paths import TRAININGS_PENDING_FILE
from .special_vehicles import SpecialVehicles
from .station_builder import StationBuilder
from .station_upgrades import StationUpgrades
from .station_needs import can_train
from .staff import load_staff, usable_people
from .error_status import step
from .vehicle_buyer import VehicleBuyer
from .vehicle_choice import to_buy

PENDING_FILE = TRAININGS_PENDING_FILE
LAST_RUN_FILE = str(TRAININGS_PENDING_FILE).replace("trainings_pending", "upgrade_last_run")

FILL_PER_RUN = 5  # vehicles a large account buys per run for parking spaces that are free
# building type -> (personnel category in vehicles.json, school building type)
CATEGORY_FOR_BUILDING = {
    0: ("Feuerwehr", 1), 18: ("Feuerwehr", 1),
    2: ("Rettungsdienst", 3), 20: ("Rettungsdienst", 3), 12: ("Rettungsdienst", 3), 21: ("Rettungsdienst", 3),
    6: ("Polizei", 8), 19: ("Polizei", 8), 11: ("Polizei", 8), 17: ("Polizei", 8),
    13: ("Polizei", 8),  # Polizeihubschrauberstation
    24: ("Polizei", 8), 29: ("Polizei", 8),  # Reiterstaffel, Autobahnpolizei
    5: ("Rettungsdienst", 3), 15: ("Rettungsdienst", 3), 25: ("Rettungsdienst", 3),  # RTH, water, mountain
    9: ("THW", 10),
}
SCHOOL_TYPES = {1, 3, 8, 10}
MAX_EXTRA_CLASSROOMS = 3
CLASSROOM_COST = 400_000
SCHOOL_COST_ESTIMATE = 1_000_000  # upper bound used for the budget check
MIN_WAITING_FOR_CLASSROOM = 10  # one full room
MIN_WAITING_FOR_SCHOOL = 30  # a whole new school only pays off for a real queue of people
PEOPLE_PER_ROOM = 10
MAX_HIRES_PER_RUN = 5
MAX_COURSES_PER_RUN = 5

_CHECKBOX_RE = re.compile(r"<input[^>]*schooling_checkbox[^>]*>")
_ATTR_RE = re.compile(r'([\w\[\]-]+)="([^"]*)"')
_OPTION_RE = re.compile(r'<option value="([a-z0-9_]+):(\d+)"[^>]*>([^<]*)</option>')
_ROOMS_RE = re.compile(r'name="building_rooms_use".*?</select>', re.S)
_DAYS_RE = re.compile(r"\((\d+) Tag")


def load_vehicle_types():
    return {int(k): v for k, v in vehicle_data.load().items()}


def trainings_for(vehicle_type, category):
    """{training_key: people needed per vehicle} for a vehicle type in a personnel category."""
    staff = vehicle_type.get("staff", {})
    result = {}
    for key, spec in staff.get("training", {}).get(category, {}).items():
        if spec.get("all"):
            result[key] = staff.get("max", 1)
        else:
            result[key] = spec.get("min", 1)
    return result


def parse_personnel(html):
    """Snippet of /buildings/<id>/schooling_personal_select -> list of {id, disabled, trainings:set}."""
    people = []
    for tag in _CHECKBOX_RE.findall(html):
        attrs = dict(_ATTR_RE.findall(tag))
        trained = {k for k, v in attrs.items() if v == "true"}
        people.append({"id": attrs.get("value"), "disabled": " disabled" in tag or "disabled=" in tag,
                       "trainings": trained})
    return people


def parse_school(html):
    """School page -> (free rooms, {training_key: (option value, days)})."""
    courses = {}
    for key, num, text in _OPTION_RE.findall(html):
        days = _DAYS_RE.search(text)
        courses[key] = (f"{key}:{num}", int(days.group(1)) if days else 7)
    rooms_block = _ROOMS_RE.search(html)
    if rooms_block:
        free = len(re.findall(r"<option", rooms_block.group(0)))
    else:
        free = 1 if 'action="/buildings/' in html and "/education" in html and courses else 0
    return free, courses


LOOK_AGAIN = (0, 2, 3, 5, 10, 10)  # seconds between the looks for a new building


class TrainingManager:
    """Runs training and expansion; also the one place where credits are spent (_can_spend, _act)."""
    def __init__(self, api, shortages, reserve=1_000_000, dry_run=True, vehicle_types=None,
                 alliance_needs=None):
        self.api = api
        self.shortages = shortages
        self.alliance_needs = alliance_needs  # None = buy for own missions only
        self.reserve = reserve
        self.keep_profit = balance.KEEP_PROFIT  # percent of the day's income, set by the dashboard
        self.own_only = False  # small accounts do not buy for the alliance, see first_stations.py
        self.budget = float("inf")  # what may still be spent today, read at the start of a run
        self.dry_run = dry_run
        self.vehicle_types = vehicle_types or load_vehicle_types()
        self.pending = self._load_pending()
        self.open_courses = []  # of the alliance, see alliance_courses.py
        self.alliance_wait = 0  # seconds a new course stays open for the alliance, read from the form
        self.people = {}  # building id -> people a school may pick
        self.fleet = ([], [])  # buildings and vehicles of this run, see course_fill.py

    # ---------- persistence of started courses ----------

    def _load_pending(self):
        """Courses started earlier that are still running."""
        try:
            with open(PENDING_FILE, "r", encoding="utf-8") as file:
                entries = json.load(file)
        except (FileNotFoundError, ValueError):
            entries = []
        return [e for e in entries if e["until"] > time.time()]

    def _save_pending(self):
        with open(PENDING_FILE, "w", encoding="utf-8") as file:
            json.dump(self.pending, file)

    def _pending_count(self, building_id, key):
        return sum(e["count"] for e in self.pending if e["building"] == building_id and e["key"] == key)

    # ---------- spending ----------

    def _can_spend(self, amount):
        """Keeps the reserve and never spends more than today brought in (balance.py), small accounts also their savings."""
        return self.credits - amount >= self.reserve and amount <= self.budget

    def _act(self, kind, message, path, method="POST", fields=None, cost=0, **data):
        """Does one paid or free action and logs it; in a trial run (dry_run) it is only logged. True if it worked."""
        if self.dry_run:
            activity.log("plan", f"[Probelauf] {message}", action=kind, cost=cost, **data)
            return True
        if method == "POST":
            ok, response = self.api.post(path, fields)
            if ok and path == "/buildings" and not self._stands(dict(fields or []).get("building[name]"), cost, response):
                print(f"   building refused: {response.get('url')}")
                activity.log("error", f"{message}: vom Spiel abgelehnt, nichts gebaut und nichts bezahlt", action=kind, **data)
                return False
        else:
            response = self.api.request(path)
            ok = 200 <= response["status"] < 400
        if ok:
            self.credits -= cost
            self.budget -= cost
            activity.log(kind, message, cost=cost, **data)
        else:
            activity.log("error", f"{message} fehlgeschlagen (HTTP {response['status']})", action=kind, **data)
        return ok

    def _stands(self, name, cost, response):
        """
        The game answers a refused building with its form again (status 200): only the page of the new building, the building
        itself or its payment counts. The game may show the last two a little later, so it looks several times.
        """
        if re.search(r"/buildings/\d+", response.get("url") or ""):
            return True
        for pause in LOOK_AGAIN:
            time.sleep(pause)
            if any(b.get("caption") == name for b in self.api.buildings()) or self.api.credits() <= self.credits - cost / 2:
                return True
        return False

    # ---------- demand ----------

    def purchase_demand(self, vehicles):
        """What to buy: own shortages without idle kinds, then kinds no alliance mission can be finished without."""
        own = unserved_demand(self.shortages.demand(), vehicles)
        return with_own(own, self.alliance_needs.demand()) if self.alliance_needs and not self.own_only else own

    def training_demand(self, buildings, vehicles):
        """
        {(school_type, key): [(building_id, missing people)]} for the vehicle types that are short
        and need a training. Missing = crew the owned vehicles need - trained - already in a course.
        """
        short_types = set()
        for label, (ids, peak) in self.shortages.demand().items():
            types = [self.vehicle_types.get(i) for i in ids if i in self.vehicle_types]
            if peak > 0 and types and all(t.get("staff", {}).get("training") for t in types):
                short_types.update(ids)

        planned = {(v["building_id"], v["vehicle_type"]) for v in vehicles if v.get("planned")}
        by_building = {}
        for v in vehicles:
            if v["vehicle_type"] in short_types or (v["building_id"], v["vehicle_type"]) in planned:
                by_building.setdefault(v["building_id"], []).append(v)

        building_type = {b["id"]: b["building_type"] for b in buildings}
        demand = {}
        self.people.clear()
        for bid, owned in by_building.items():
            category, school = CATEGORY_FOR_BUILDING.get(building_type.get(bid), (None, None))
            if not category:
                continue
            needed, seats_for = {}, {}  # course -> people needed / vehicles that need it
            for v in owned:
                for key, per_vehicle in trainings_for(self.vehicle_types[v["vehicle_type"]], category).items():
                    needed[key] = needed.get(key, 0) + per_vehicle
                    seats_for.setdefault(key, set()).add(v.get("id"))
            if not needed:
                continue
            people = parse_personnel(self.api.get_html(f"/buildings/{bid}/schooling_personal_select"))
            self.people[bid] = people
            staff = load_staff(self.api, bid)
            for key, need in needed.items():
                trained = len(usable_people(staff, key, seats_for[key] - {None}))
                missing = need - trained - self._pending_count(bid, key)
                if missing > 0:
                    demand.setdefault((school, key), []).append((bid, missing))
        return demand

    def _school_page(self, school_id):
        page = self.api.get_html(f"/buildings/{school_id}")
        self.alliance_wait = alliance_courses.shortest_wait(page)
        return parse_school(page)

    def _pick_people(self, building_id, key, count, taken):
        """Untrained, free people; those without any other training first."""
        candidates = [p for p in self.people.get(building_id, [])
                      if not p["disabled"] and key not in p["trainings"] and p["id"] not in taken]
        candidates.sort(key=lambda p: len(p["trainings"]))
        return [p["id"] for p in candidates[:count]]

    # ---------- actions ----------

    def start_courses(self, demand, schools, keep_free=0, limit=MAX_COURSES_PER_RUN, first=()):
        """Seats in open alliance courses first, own courses for the rest. keep_free: rooms per school type that must stay empty, first: courses that go before the others."""
        started = 0
        taken = set()  # nobody can sit in two courses
        demand = alliance_courses.join(self, demand, taken)
        usable = {}  # school type -> rooms that may still be used
        rooms_short = {}  # school type -> people that found no free room
        school_pages = {}
        for (school_type, key), needs in sorted(
                demand.items(), key=lambda kv: (kv[0][1] not in first, -sum(m for _, m in kv[1]))):
            people_needed = sum(m for _, m in needs)
            own = [s for s in schools if s["building_type"] == school_type]
            if keep_free and school_type not in usable:
                for s in own:
                    school_pages[s["id"]] = self._school_page(s["id"])
                usable[school_type] = sum(school_pages[s["id"]][0] for s in own) - keep_free
            for school in own:
                if started >= limit or people_needed <= 0:
                    break
                if school["id"] not in school_pages:
                    school_pages[school["id"]] = self._school_page(school["id"])
                all_free, courses = school_pages[school["id"]]
                free = min(all_free, usable.get(school_type, all_free))
                if free <= 0 or key not in courses:
                    continue
                selected, origin = [], {}
                for bid, missing in needs:
                    for pid in self._pick_people(bid, key, min(missing, free * PEOPLE_PER_ROOM - len(selected)), taken):
                        taken.add(pid)
                        selected.append(pid)
                        origin[bid] = origin.get(bid, 0) + 1
                if not selected:
                    break
                rooms = min(free, math.ceil(len(selected) / PEOPLE_PER_ROOM))
                value, days = courses[key]
                extra = course_fill.extra_people(self, key, school_type, rooms * PEOPLE_PER_ROOM - len(selected), demand, taken, origin)
                people = selected + [pid for picked in extra.values() for pid in picked]
                wait, first_time = (False, False) if self.dry_run else course_fill.has_to_wait(key, len(people))
                if wait:
                    taken.difference_update(selected)
                    people_needed = 0  # they wait for company, not for a room
                    if first_time:
                        activity.log("info", f"Lehrgang {key} wartet bis zu 12 Stunden auf weitere Teilnehmer (bisher {len(people)})")
                    break
                taken.update(people)
                wait = self.alliance_wait if len(people) < rooms * PEOPLE_PER_ROOM else 0  # seats left for the alliance
                fields = [("utf8", "✓"), ("education_select", value), ("building_rooms_use", str(rooms)),
                          ("alliance[duration]", str(wait)), ("alliance[cost]", str(alliance_courses.SEAT_PRICE if wait else 0)), ("commit", "Ausbilden"),
                          *(("personal_ids[]", pid) for pid in people)]
                message = f"Lehrgang {key} gestartet: {len(people)} Personen in {school['caption']} ({rooms} Raum/Räume, {days} Tage" + (", freie Plätze für den Verband)" if wait else ")")
                if self._act("training", message, f"/buildings/{school['id']}/education", fields=fields,
                             school=school["id"], key=key, people=len(people)):
                    if not self.dry_run:  # a planned course must not block the real one later
                        until = time.time() + wait + days * 86400
                        for bid in {**origin, **extra}:
                            count = origin.get(bid, 0) + len(extra.get(bid, ()))
                            self.pending.append({"building": bid, "key": key, "count": count, "until": until})
                            for person in self.people.get(bid, []):  # the page is not read again in this run
                                person["disabled"] = person["disabled"] or person["id"] in taken
                    school_pages[school["id"]] = (all_free - rooms, courses)
                    if school_type in usable:
                        usable[school_type] -= rooms
                    people_needed -= len(selected)
                    needs = [(bid, m - origin.get(bid, 0)) for bid, m in needs if m - origin.get(bid, 0) > 0]
                    started += 1
            if people_needed > 0:
                rooms_short[school_type] = rooms_short.get(school_type, 0) + people_needed
        self._save_pending()
        return rooms_short

    def add_capacity(self, rooms_short, schools, buildings):
        """One classroom (or one new school) per school type that ran out of rooms."""
        for school_type, people in rooms_short.items():
            own = [s for s in schools if s["building_type"] == school_type]
            if people < MIN_WAITING_FOR_CLASSROOM:
                activity.log("info", f"{people} Personen warten auf einen Lehrgang (Schultyp {school_type}) "
                                     f"- zu wenige für einen neuen Klassenraum")
                continue
            if any(isinstance(e, dict) and not e.get("available", True)
                   for s in own for e in s.get("extensions", [])):
                activity.log("info", f"Klassenraum im Bau (Schultyp {school_type}) - kein weiterer Kauf")
                continue
            expandable = sorted((s for s in own if len(s.get("extensions", [])) < MAX_EXTRA_CLASSROOMS),
                                key=lambda s: len(s.get("extensions", [])))
            if expandable:
                school = expandable[0]
                if not self._can_spend(CLASSROOM_COST):
                    activity.log("info", f"Klassenraum für {school['caption']} nötig, aber Reserve erreicht")
                    continue
                index = len(school.get("extensions", []))
                self._act("classroom", f"Klassenraum {index + 1} in {school['caption']} gebaut ({people} Personen warten)",
                          f"/buildings/{school['id']}/extension/credits/{index}?redirect_building_id={school['id']}",
                          cost=CLASSROOM_COST, school=school["id"])
            elif people < MIN_WAITING_FOR_SCHOOL:
                activity.log("info", f"Alle Schulen (Typ {school_type}) voll, {people} Personen warten "
                                     f"- zu wenige für eine neue Schule, warten auf freie Räume")
            elif self._can_spend(SCHOOL_COST_ESTIMATE):
                self._build_school(school_type, own, buildings, f"{people} Personen warten")
            else:
                activity.log("info", f"Neue Schule (Typ {school_type}) nötig, aber Reserve erreicht")

    def _build_school(self, school_type, own_schools, buildings, reason, price=SCHOOL_COST_ESTIMATE):
        """Builds one more school of this type near the centre. reason: shown in the log."""
        # schools serve the whole area: as central as possible inside the core area
        category = next((c for t, (c, s) in CATEGORY_FOR_BUILDING.items() if s == school_type), None)
        site = placement.central_site(buildings)
        if not site:
            return
        lat, lng, dist = site
        name = f"Schule {category} {len(own_schools) + 1} (Bot)"
        fields = [("utf8", "✓"), ("building[building_type]", str(school_type)), ("building[name]", name),
                  ("building[latitude]", f"{lat:.6f}"), ("building[longitude]", f"{lng:.6f}"),
                  ("building[address]", ""), ("build_with_coins", ""), ("build_as_alliance", ""),
                  ("commit", "Bauen")]
        self._act("school", f"Neue {category}-Schule gebaut: {name}, {dist:.1f} km vom Zentrum ({reason})",
                  "/buildings", fields=fields, cost=price, building_type=school_type)

    def hire(self, buildings, vehicles):
        """Starts a 3-day hiring phase where a station has fewer people than vehicle seats."""
        by_building = {}
        for v in vehicles:
            by_building.setdefault(v["building_id"], []).append(v)
        gaps = []
        for b in buildings:
            if b["building_type"] in SCHOOL_TYPES or b.get("hiring_phase") or b.get("hiring_automatic"):
                continue
            need = crew_needed(by_building.get(b["id"], []), self.vehicle_types)
            if need > b.get("personal_count", 0):
                gaps.append((need - b.get("personal_count", 0), b))
        for gap, b in sorted(gaps, key=lambda g: -g[0])[:MAX_HIRES_PER_RUN]:
            self._act("hire", f"Personalwerbung (3 Tage) in {b['caption']}: {gap} Personen fehlen",
                      f"/buildings/{b['id']}/hire_do/3", method="GET", building=b["id"], gap=gap)

    @staticmethod
    def last_run():
        """Time of the last run, 0 if there was none; kept in a file so a restart does not trigger an extra run."""
        try:
            with open(LAST_RUN_FILE, "r", encoding="utf-8") as file:
                return float(file.read().strip() or 0)
        except (FileNotFoundError, ValueError):
            return 0.0

    def run(self):
        """
        One complete run: plan special vehicles, start courses, add rooms, hire, buy vehicles, build and upgrade.
        The order matters: crews of existing and planned vehicles come before anything new.
        """
        with open(LAST_RUN_FILE, "w", encoding="utf-8") as file:  # survives restarts
            file.write(str(time.time()))
        self.credits = self.api.credits()
        self.budget = balance.left_to_spend(balance.today(self.api.get_html(balance.DAY_PAGE)), self.keep_profit)
        buildings = self.api.buildings()
        build_zone.fix_core(buildings)
        vehicles = self.api.vehicles()
        stations = first_stations.count(buildings)
        self.own_only = stations < first_stations.SAVING_STATIONS
        activity.set_state(saving=self.own_only)
        if self.own_only:
            self.budget = max(0, self.credits - self.reserve)
        schools = [b for b in buildings if b["building_type"] in SCHOOL_TYPES]
        with step("Verbandslehrgänge"):
            self.open_courses = alliance_courses.load(self.api)
        if stations < first_stations.FIRST_STATIONS and not schools and not self.open_courses:
            return first_stations.FirstStations(self).run(buildings, vehicles)

        special = SpecialVehicles(self, self.vehicle_types)
        with step("Planung Sonderfahrzeuge"):
            wanted = self.purchase_demand(vehicles)
            if self.own_only:  # without a school the crew would never be ready, see first_needs.py
                wanted = {label: (ids, n) for label, (ids, n) in wanted.items()
                          if not ids or can_train(self.vehicle_types.get(to_buy(ids)[0], {}), buildings, self.open_courses)}
            special.plan(wanted, buildings, vehicles)
        builder = StationBuilder(self, self.vehicle_types)
        plans = special.virtual_vehicles()
        with_plans = vehicles + plans + builder.extension_vehicles(vehicles + plans)

        self.fleet = (buildings, with_plans)
        small, hiring = first_stations.FirstStations(self), set()
        if self.own_only:
            hiring = small.complete(buildings, with_plans)
            vehicles = self.api.vehicles()  # with the ones just bought: their crew is taken
            with_plans = vehicles + [v for v in with_plans if v.get("planned")]
            self.fleet = (buildings, with_plans)
        demand = self.training_demand(buildings, with_plans)
        summary = {f"{key}": sum(m for _, m in needs) for (_, key), needs in demand.items()}
        activity.set_state(credits=self.credits, training_demand=summary,
                           schools=len(schools), trainings_pending=len(self.pending))
        activity.log("info", f"Ausbildungsbedarf: {summary or 'keiner'} | Credits {self.credits:,} | "
                             f"heute noch für den Ausbau frei: {self.budget:,}".replace(",", "."))

        rooms_short = self.start_courses(demand, schools)
        if rooms_short:
            self.add_capacity(rooms_short, schools, buildings)
        with step("Freie Klassenräume füllen"):
            ClassroomFill(self).run(buildings, with_plans, schools)
        self.hire([b for b in buildings if b["id"] not in hiring], with_plans)
        with step("Besatzung zuweisen"):
            special.crew_parked(vehicles)
        with step("Kauf Sonderfahrzeuge"):
            special.buy_ready(buildings, vehicles, self.alliance_needs.demand() if self.alliance_needs and not self.own_only else {})
        with step("Fahrzeugkauf"):  # vehicles for the measured shortages, only where the crew is already there
            buyer = VehicleBuyer(self, self.vehicle_types)
            buyer.run(self.purchase_demand(vehicles), buildings, with_plans)
            special.no_slot += buyer.no_slot
        if not self.own_only:
            with step("Freie Stellplätze füllen"):  # only kinds that are mostly on the road, see station_needs.py
                small.fill(buildings, self.api.vehicles() + [v for v in with_plans if v.get("planned")], FILL_PER_RUN)
        builder.run(special.no_slot, buildings, vehicles, special, hold=small.hold,
                    build=(lambda b: small.build(b, first_stations.SAVING_STATIONS)) if self.own_only else None)
        buildings = self.api.buildings()
        area_map.save(buildings)
        StationUpgrades(builder).run(buildings, vehicles, special, hold=small.hold)
        with step("Freigabe im Verband"):
            building_share.share(builder, buildings)
        if not small.hold:
            HospitalUpgrades(builder).run(buildings)
        activity.set_state(credits=self.credits)
