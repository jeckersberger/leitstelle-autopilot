"""
Special vehicles whose crew needs a course: plan a station, train the crew there, then buy.

A course takes days, but shortages are only remembered for hours. So a plan is stored until its
vehicle is bought. A plan counts as a vehicle of its station: training and hiring provide the
crew for it, and no other purchase can use these people.
"""
import json
import time

from . import activity
from .fleet import free_by_type
from .paths import RUNTIME_DIR
from .placement import main_area
from .staff import load_staff, usable_people
from .no_crew import AT_STATION
from .vehicle_choice import to_buy
from .vehicle_buyer import VehicleBuyer, available_people, buy_link, crew_on_page, free_personnel, trained_seats

PLANS_FILE = RUNTIME_DIR / "vehicle_plans.json"
MAX_OPEN_PLANS = 10
MAX_PLANS_PER_TYPE = 3
ENOUGH_IDLE = 3  # do not buy a planned vehicle while this many of its type stand idle
PLAN_MAX_AGE = 14 * 86400  # give up when the slot or the people never become available
MAX_CREWED_PER_RUN = 10  # parked vehicles whose crew is looked at per run
MAX_STATIONS_CHECKED = 8  # purchase pages opened per run while looking for a free slot


def single_course(vehicle_type):
    """The course the crew or a part of it needs, None for types without one or with several (e.g. ITW)."""
    staff = vehicle_type.get("staff", {})
    courses = set()
    for by_course in (staff.get("training") or {}).values():
        if len(by_course) != 1 or not all(spec.get("all") or spec.get("min") for spec in by_course.values()):
            return None
        courses.update(by_course)
    return courses.pop() if len(courses) == 1 and staff.get("max") and (vehicle_type.get("credits") or 0) > 0 else None


WINCH = {157, 156}  # helicopters whose crew needs two courses, one of them for the winch


def course_seats(type_id, vehicle_type):
    """{course: people on board who need it}, the rarest one first; empty if the bot cannot plan the type."""
    if type_id in WINCH:
        courses = {c: spec.get("min") or 1 for by_course in ((vehicle_type.get("staff") or {}).get("training") or {}).values()
                   for c, spec in by_course.items()}
        return dict(sorted(courses.items(), key=lambda c: "lift" not in c[0]))
    course = single_course(vehicle_type)
    return {course: trained_seats(vehicle_type)} if course else {}


class SpecialVehicles:
    """Keeps the purchase plans and buys a planned vehicle once its crew is trained."""
    def __init__(self, manager, vehicle_types, path=None, buyer=None):
        """manager: TrainingManager (api, dry_run, _can_spend, _act)."""
        self.manager = manager
        self.api = manager.api
        self.types = vehicle_types
        self.path = path or PLANS_FILE
        self.seats = {i: s for i, s in ((i, course_seats(i, t)) for i, t in vehicle_types.items()) if s}
        self.courses = {i: next(iter(s)) for i, s in self.seats.items()}
        self.buyer = buyer or VehicleBuyer(manager, vehicle_types)
        self.no_slot = []  # types that are short but found no station
        self.plans = self._load()  # [{"type", "building", "ts"}]

    def _load(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _save(self):
        if not self.manager.dry_run:  # a trial run must not leave plans for the real one
            self.path.write_text(json.dumps(self.plans), encoding="utf-8")

    def _crew(self, type_id):
        return self.types[type_id]["staff"]["max"]

    def _trained(self, type_id):
        return trained_seats(self.types[type_id])

    def _slot_link(self, building_id, type_id):
        return buy_link(self.api.get_html(f"/buildings/{building_id}/vehicles/new"), type_id)

    def virtual_vehicles(self):
        """The plans in the shape of /api/vehicles entries."""
        return [{"building_id": p["building"], "vehicle_type": p["type"], "planned": True} for p in self.plans]

    def plan(self, demand, buildings, vehicles):
        """Drops outdated plans and adds plans for the measured shortage."""
        names = {b["id"]: b["caption"] for b in buildings}
        self.plans = [p for p in self.plans if p["building"] in names and p["type"] in self.courses
                      and (p.get("station") or time.time() - p["ts"] < PLAN_MAX_AGE)]
        for ids, amount in demand.values():
            type_id = to_buy(ids)[0] if ids else None
            if type_id not in self.courses:
                continue
            same = {type_id, ids[0]}  # a plan for the similar type counts as well
            open_plans = sum(p["type"] in same for p in self.plans)
            missing = amount - open_plans - sum(self.buyer._bought_recently(i) for i in same)
            for _ in range(max(0, min(missing, MAX_PLANS_PER_TYPE - open_plans, MAX_OPEN_PLANS - len(self.plans)))):
                station = self._find_station(type_id, buildings, vehicles)
                if not station:
                    self.no_slot.append(type_id)
                    activity.log("info", f"{self.types[type_id]['caption']} fehlt, aber im und um das Hauptgebiet gibt es "
                                         f"keinen freien Stellplatz mit genug Personal")
                    break
                self.plans.append({"type": type_id, "building": station["id"], "ts": time.time()})
                self._log_plan(type_id, station)
        self._save()

    def plan_for_station(self, type_id, station):
        """First vehicle of a new station: bought even if others of its kind stand idle elsewhere."""
        self.plans.append({"type": type_id, "building": station["id"], "ts": time.time(), "station": True})
        self._log_plan(type_id, station)
        self._save()

    def _log_plan(self, type_id, station):
        prefix = "[Probelauf] " if self.manager.dry_run else ""
        activity.log("plan", f"{prefix}{self.types[type_id]['caption']} geplant für {station['caption']}: "
                             f"erst Besatzung ausbilden, dann kaufen", building=station["id"], vehicle_type=type_id)

    def _find_station(self, type_id, buildings, vehicles):
        """Main areas and their belt only; stations that already run this type first (they have trained people)."""
        allowed = set(self.types[type_id].get("possibleBuildings") or [])
        area = main_area(buildings)
        free = free_personnel(buildings, vehicles + self.virtual_vehicles(), self.types)
        planned = {p["building"] for p in self.plans}
        owners = {v["building_id"] for v in vehicles if v["vehicle_type"] == type_id}
        candidates = [b for b in buildings
                      if b["building_type"] in allowed and b.get("enabled", True) and b["id"] not in planned
                      and free[b["id"]] >= self._crew(type_id) and area.contains(b["latitude"], b["longitude"])]
        candidates.sort(key=lambda b: (b["id"] not in owners, -area.density(b["latitude"], b["longitude"])))
        return next((b for b in candidates[:MAX_STATIONS_CHECKED] if self._slot_link(b["id"], type_id)), None)

    def _spare_trained(self, building_id, course, vehicles):
        """Trained people left when the vehicles the station already has are crewed; they look free while parked."""
        own = [v for v in vehicles if v["building_id"] == building_id and course in self.seats.get(v["vehicle_type"], ())]
        people = usable_people(load_staff(self.api, building_id), course, {v.get("id") for v in own})
        return len(people) - sum(self.seats[v["vehicle_type"]][course] for v in own)

    def crew_parked(self, vehicles):
        """
        Binds trained people to parked vehicles that have too few to leave; otherwise they ride along on other
        vehicles. Only empty seats, nobody is taken from another vehicle. Returns the number of vehicles crewed.
        """
        whole = {i for i in self.courses if self._trained(i) == self._crew(i)}  # with a mixed crew the game fills the seats
        short = [v for v in vehicles if v["vehicle_type"] in whole and v.get("fms_real") == AT_STATION
                 and (v.get("assigned_personnel_count") or 0) < (self.types[v["vehicle_type"]]["staff"].get("min") or 1)]
        crewed = 0
        for v in short:
            if crewed >= MAX_CREWED_PER_RUN:
                break
            staff, course = self.types[v["vehicle_type"]]["staff"], self.courses[v["vehicle_type"]]
            page = self.api.get_html(f"/vehicles/{v['id']}/zuweisung")
            on_board, free = crew_on_page(page, v["id"]), len(available_people(page, course))
            least = staff.get("min") or 1
            if on_board >= least or on_board + free < least:
                continue  # crewed already, or not enough trained people: a course has to come first
            seats = v.get("max_personnel_override") or staff["max"]
            prefix = "[Probelauf] " if self.manager.dry_run else ""
            bound = min(seats, on_board + free) if self.manager.dry_run else self.buyer.assign_crew(v["id"], seats, course)
            crewed += 1
            activity.log("plan" if prefix else "info", f"{prefix}Besatzung fest zugewiesen: {v.get('caption') or v['id']} "
                                                       f"{bound}/{seats}", vehicle=v["id"])
        return crewed

    def buy_ready(self, buildings, vehicles, alliance=None):
        """
        Buys every planned vehicle whose crew is trained and free; returns their number.
        alliance: {label: (ids, amount)} short for one alliance mission, bought although others of the kind stand idle.
        """
        needed = {i for ids, _ in (alliance or {}).values() if ids for i in (ids[0], to_buy(ids)[0])}
        names = {b["id"]: b["caption"] for b in buildings}
        free = free_personnel(buildings, vehicles + self.virtual_vehicles(), self.types)  # plans included
        idle = free_by_type(vehicles)
        bought = []
        for plan in list(self.plans):
            type_id, sid = plan["type"], plan["building"]
            crew, seats, price = self._trained(type_id), self.seats.get(type_id, {}), self.types[type_id]["credits"]
            if idle.get(type_id, 0) >= ENOUGH_IDLE and not plan.get("station") and type_id not in needed:  # no longer short; the plan expires by itself
                continue
            if not seats or free.get(sid, -1) < 0 or not self.manager._can_spend(price):
                continue
            spare = {course: self._spare_trained(sid, course, vehicles) for course in seats}
            if any(spare[course] < needed_people for course, needed_people in seats.items()):
                continue
            trained = min(spare.values())
            link = self._slot_link(sid, type_id)
            message = f"{self.types[type_id]['caption']} gekauft für {names[sid]} ({trained} Ausgebildete frei, gebraucht {crew})"
            if link and self.manager._act("purchase", message, link, method="GET", cost=price,
                                          building=sid, vehicle_type=type_id):
                bought.append((sid, type_id))
                self.plans.remove(plan)
                if not self.manager.dry_run:
                    self.buyer.recent.append({"ts": time.time(), "type": type_id, "building": sid})
                    self._save()  # at once: a crash must not lead to a second purchase
                    self.buyer._save()
        if bought and not self.manager.dry_run:
            self.buyer._crew_new_vehicles(bought, self.seats)
        return len(bought)
