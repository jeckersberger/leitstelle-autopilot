"""
Buys vehicles for measured shortages - only where the station has enough free personnel.

Free personnel of a station = people employed there minus the seats of all its vehicles. A vehicle is only bought if the station can fill all of its seats (staff max) right
away; after buying, the crew is assigned from available people (untrained ones first).

Only stations in the main areas (placement.py) get vehicles. Types whose crew needs a course are
handled by special_vehicles.py. Payment is always credits (never coins), the reserve is kept.
"""
import json
import re
import time
from collections import Counter

from . import activity
from .paths import RUNTIME_DIR
from .placement import main_area
from .staff import in_class
from .vehicle_choice import to_buy

PURCHASES_FILE = RUNTIME_DIR / "purchases.json"
PURCHASE_MEMORY = 6 * 3600   # same window as the shortage measurement
MAX_PURCHASES_PER_RUN = 10
MAX_PER_TYPE_PER_RUN = 5
CREW_CHECK_DELAY = 5  # seconds

_BUY_LINK_RE = re.compile(r'<a\b[^>]*href="(/buildings/\d+/vehicle/\d+/(\d+)/credits\?[^"]*)"[^>]*>', re.I)
_ROW_RE = re.compile(r'<tr id="personal_\d+"[^>]*data-filterable-by="([^"]*)"[^>]*>(.*?)</tr>', re.S | re.I)
_ASSIGN_RE = re.compile(r'href="(/vehicles/\d+/zuweisungDo/\d+)"')


# button of people already bound to this vehicle; its link has the same address but removes them again
BOUND = "btn-assigned"
BOUND_ELSEWHERE = "btn-warning"  # people bound to another vehicle; clicking would take them away from there


def _courses(vehicle_type):
    return {c for by_course in (vehicle_type.get("staff", {}).get("training") or {}).values() for c in by_course}


def trained_seats(vehicle_type):
    """People on board that need the course: the whole crew or only some of them."""
    staff = vehicle_type.get("staff", {})
    specs = [spec for by_course in (staff.get("training") or {}).values() for spec in by_course.values()]
    return max((staff.get("max") or 0 if spec.get("all") else spec.get("min") or 0 for spec in specs), default=0)


def buy_link(page, type_id):
    """Credits buy link for the vehicle type if its button is active (free slot, extension present)."""
    for match in _BUY_LINK_RE.finditer(page or ""):
        if int(match.group(2)) == type_id and "disabled" not in match.group(0):
            return match.group(1).replace("&amp;", "&")
    return None


def available_people(page, course=None):
    """Assign links of free people ('Verfügbar'), untrained first; with a course only people who have it."""
    untrained, trained = [], []
    for trainings, row in _ROW_RE.findall(page or ""):
        if "Verfügbar" not in row or BOUND in row or BOUND_ELSEWHERE in row:
            continue
        if course and f"&quot;{course}&quot;" not in trainings:
            continue
        link = _ASSIGN_RE.search(row)
        if link:
            (untrained if trainings.strip() in ("", "[]") else trained).append(link.group(1))
    return untrained + trained


def crew_on_page(page, vehicle_id):
    """People bound to this vehicle or sitting in it ('Im Fahrzeug') on its assignment page."""
    seated = f'Im Fahrzeug: <a href="/vehicles/{vehicle_id}"'
    return sum(1 for _, row in _ROW_RE.findall(page or "") if BOUND in row or seated in row)


def free_personnel(buildings, vehicles, types=None):
    """
    building id -> people left when every vehicle of the station is fully crewed.
    assigned_personnel_count alone is too low: it only counts people tied to a vehicle.
    """
    seated = {}
    for v in vehicles:
        staff = (types or {}).get(v.get("vehicle_type"), {}).get("staff", {})
        seats = v.get("max_personnel_override") or staff.get("max") or 0
        needed = max(seats, v.get("assigned_personnel_count") or 0)
        seated[v["building_id"]] = seated.get(v["building_id"], 0) + needed
    return {b["id"]: (b.get("personal_count") or 0) - seated.get(b["id"], 0) for b in buildings}


class VehicleBuyer:
    """Buys vehicles without a course requirement for the measured shortage and checks their crew."""
    def __init__(self, manager, vehicle_types, path=None):
        """manager: TrainingManager (api, credits, reserve, dry_run, _act)."""
        self.manager = manager
        self.api = manager.api
        self.types = vehicle_types
        self.path = path or PURCHASES_FILE
        self.recent = self._load()
        self.no_slot = []  # types that are short but found no station

    def _load(self):
        """Purchases that are still inside the measuring window; they must not be bought twice."""
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entries = []
        return [e for e in entries if time.time() - e["ts"] < PURCHASE_MEMORY]

    def _save(self):
        self.path.write_text(json.dumps(self.recent), encoding="utf-8")

    def _bought_recently(self, type_id):
        return sum(1 for e in self.recent if e["type"] == type_id)

    def _crew(self, type_id):
        if self._tow_types(type_id):
            return 0  # the crew sits in the towing vehicle
        staff = self.types.get(type_id, {}).get("staff", {})
        return staff.get("max") or staff.get("min") or 1

    def _tow_types(self, type_id):
        """For a trailer whose people need a course: the towing vehicles whose whole crew has it (e.g. GW-TeSi)."""
        t = self.types.get(type_id, {})
        wanted = _courses(t)
        if not t.get("isTrailer") or not wanted:
            return []
        return [i for i in t.get("tractiveVehicles") or [] if i in self.types and _courses(self.types[i]) == wanted
                and trained_seats(self.types[i]) == self.types[i]["staff"].get("max")]

    def buyable(self, type_id):
        t = self.types.get(type_id)
        return bool(t) and (t.get("credits") or 0) > 0 and bool(not t.get("staff", {}).get("training") or self._tow_types(type_id))

    def wanted(self, demand):
        """[([type ids, best one first], count)] still missing after recent purchases, biggest first."""
        result = []
        for label, (ids, amount) in demand.items():
            options = [i for i in (to_buy(ids) if ids else ()) if self.buyable(i)]
            missing = amount - sum(self._bought_recently(i) for i in options)
            if options and missing > 0:
                result.append((options, min(missing, MAX_PER_TYPE_PER_RUN)))
        return result

    def stations(self, type_id, buildings, free, vehicles):
        """Stations in the main areas that may host the type and have enough free people: the station
        kinds that already run most vehicles of this type first, then the densest surroundings."""
        allowed = set(self.types[type_id].get("possibleBuildings") or [])
        crew = self._crew(type_id)
        by_kind = {}
        kind_of = {b["id"]: b["building_type"] for b in buildings}
        for v in vehicles:
            if v["vehicle_type"] == type_id and v["building_id"] in kind_of:
                by_kind[kind_of[v["building_id"]]] = by_kind.get(kind_of[v["building_id"]], 0) + 1
        area = main_area(buildings)
        tow = self._tow_types(type_id)
        if tow:  # one trailer per towing vehicle
            allowed_ids = Counter(v["building_id"] for v in vehicles if v["vehicle_type"] in tow and not v.get("planned"))
            allowed_ids.subtract(v["building_id"] for v in vehicles if v["vehicle_type"] == type_id)
            buildings = [b for b in buildings if allowed_ids[b["id"]] > 0]
        candidates = [b for b in buildings
                      if b["building_type"] in allowed and b.get("enabled", True) and free.get(b["id"], 0) >= crew
                      and area.contains(b["latitude"], b["longitude"])]
        return sorted(candidates, key=lambda b: (-by_kind.get(b["building_type"], 0),
                                                 -area.density(b["latitude"], b["longitude"]), -free[b["id"]]))

    def assign_crew(self, vehicle_id, seats, course=None):
        """
        Makes sure the vehicle has `seats` people. The game normally crews a new vehicle by itself
        (a moment after the purchase; /api/vehicles shows it even later), so the assignment page
        is checked first and only missing seats are filled (the assign link is a POST).
        Returns the crew on board afterwards.
        """
        page = self.api.get_html(f"/vehicles/{vehicle_id}/zuweisung")
        on_board = crew_on_page(page, vehicle_id)
        for link in available_people(page, course)[:max(0, seats - on_board)]:
            self.api.post(link)
        if on_board < seats:
            on_board = crew_on_page(self.api.get_html(f"/vehicles/{vehicle_id}/zuweisung"), vehicle_id)
        return on_board

    def run(self, demand, buildings, vehicles):
        """Buys what is missing; returns the number of vehicles bought."""
        free = free_personnel(buildings, vehicles, self.types)
        names = {b["id"]: b["caption"] for b in buildings}
        bought, asked = [], set()  # asked: stations whose people in class are already subtracted
        for options, count in self.wanted(demand):
            before, full = len(bought), set()  # full: stations without a slot, a similar type does not fit either
            for type_id, station in ((i, s) for i in options for s in self.stations(i, buildings, free, vehicles)):
                sid, caption = station["id"], self.types[type_id]["caption"]
                price, crew = self.types[type_id]["credits"], self._crew(type_id)
                if sid in full:
                    continue
                # several vehicles per station, as long as a full crew and a slot are free
                while count > 0 and len(bought) < MAX_PURCHASES_PER_RUN and free[sid] >= crew:
                    if not self.manager._can_spend(price):
                        print(f"Vehicle purchase: credit reserve reached ({caption})")
                        return self._finish(bought)
                    link = buy_link(self.api.get_html(f"/buildings/{sid}/vehicles/new"), type_id)
                    if not link:
                        full.add(sid)
                        break  # no free slot / extension missing
                    if crew and sid not in asked:
                        asked.add(sid)
                        free[sid] -= in_class(self.api, sid)
                        if free[sid] < crew:
                            break  # the vehicle would stand empty until they are back
                    message = f"{caption} gekauft für {names[sid]} ({free[sid]} freie Leute, Besatzung {crew})"
                    if not self.manager._act("purchase", message, link, method="GET", cost=price,
                                             building=sid, vehicle_type=type_id):
                        break
                    free[sid] -= crew  # these people are planned for the new vehicle
                    count -= 1
                    bought.append((sid, type_id))
                    if not self.manager.dry_run:
                        self.recent.append({"ts": time.time(), "type": type_id, "building": sid})
                    if self.manager.dry_run or not crew:
                        break  # a plan does not fill the slot, so the page would offer it again
                if count <= 0 or len(bought) >= MAX_PURCHASES_PER_RUN:
                    break
            if count > 0 and len(bought) == before:
                self.no_slot.append(options[0])
                activity.log("info", f"{self.types[options[0]]['caption']} fehlt, aber im und um das Hauptgebiet gibt es keinen freien "
                                     f"Stellplatz mit genug Personal")
        return self._finish(bought)

    def _finish(self, bought):
        if bought and not self.manager.dry_run:
            self._save()
            self._crew_new_vehicles(bought)
        return len(bought)

    def _crew_new_vehicles(self, bought, courses=None):
        """Checks (and if needed fills) the crew of the vehicles just bought; courses: {type: {course: people}}."""
        time.sleep(CREW_CHECK_DELAY)  # the game assigns the crew a moment after the purchase
        wanted = {}
        for building, type_id in bought:
            wanted[(building, type_id)] = wanted.get((building, type_id), 0) + 1
        # newest vehicles have the highest ids; the API may still report them without crew
        for v in sorted(self.api.vehicles(), key=lambda v: -v["id"]):
            key = (v["building_id"], v["vehicle_type"])
            if wanted.get(key):
                wanted[key] -= 1
                if not self.types.get(v["vehicle_type"], {}).get("staff", {}).get("max"):
                    continue  # trailers have no seats
                seats = self._crew(v["vehicle_type"])
                trained = on_board = 0
                for course, people in ((courses or {}).get(v["vehicle_type"]) or {}).items():
                    trained = min(seats, trained + people)
                    on_board = self.assign_crew(v["id"], trained, course)
                if trained < seats:  # the others need no course
                    on_board = self.assign_crew(v["id"], seats)
                kind = "purchase" if on_board >= seats else "error"
                activity.log(kind, f"Besatzung {v.get('caption') or v['id']}: {on_board}/{seats}", vehicle=v["id"])
