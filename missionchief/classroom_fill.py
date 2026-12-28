"""
Uses classrooms that would stay empty: courses at own schools are free, only the people are away.

First the crews that owned vehicles still lack, then one spare trained crew per special vehicle type of a
station (several for types that are short right now), so a further vehicle can be bought at once when it is short. Spare crews come only from people a
station has beyond the seats of all its vehicles, and some rooms stay free for a sudden shortage.
"""
import json
import time

from .paths import RUNTIME_DIR
from .staff import load_staff, usable_people

STATE_FILE = RUNTIME_DIR / "classroom_fill.json"
INTERVAL = 6 * 3600   # reads the staff of every station with special vehicles, so not every run
KEEP_FREE = 2         # rooms per school type
MIN_PEOPLE = 5        # do not occupy a room with a few spare people
MAX_COURSES = 40
CREWS_WHEN_SHORT = 5  # spare crews per station for types with a measured shortage


class ClassroomFill:
    """Starts courses in rooms that would stay empty: crews for own vehicles first, then spare people."""
    def __init__(self, manager, path=None):
        """manager: TrainingManager (api, vehicle_types, start_courses, pending ...)."""
        self.manager = manager
        self.path = path or STATE_FILE

    def _due(self):
        try:
            return time.time() - json.loads(self.path.read_text(encoding="utf-8")) >= INTERVAL
        except (OSError, ValueError, TypeError):
            return True

    def _station_needs(self, building, owned, seats, category, trainings_for, short=()):
        """{course: (missing for owned vehicles, spare people to train)} of one station."""
        manager, bid = self.manager, building["id"]
        needed, crew, seats_for = {}, {}, {}
        for v in owned:
            for key, amount in trainings_for(manager.vehicle_types[v["vehicle_type"]], category).items():
                if amount > 0:
                    needed[key] = needed.get(key, 0) + amount
                    crews = CREWS_WHEN_SHORT if v["vehicle_type"] in short else 1
                    crew[key] = max(crew.get(key, 0), amount * crews)
                    seats_for.setdefault(key, set()).add(v.get("id"))
        if not needed:
            return {}
        staff = load_staff(manager.api, bid)
        spare = len(staff) - seats - sum(e["count"] for e in manager.pending if e["building"] == bid)
        result = {}
        for key in sorted(needed, key=lambda k: crew[k]):
            have = len(usable_people(staff, key, seats_for[key] - {None})) + manager._pending_count(bid, key)
            gap = max(0, needed[key] - have)
            reserve = max(0, min(needed[key] + crew[key] - have - gap, spare - gap))
            if gap or reserve:
                spare -= gap + reserve
                result[key] = (gap, reserve)
        return result

    def run(self, buildings, vehicles, schools):
        """Starts the courses; returns {course: people wanted}."""
        from .training_manager import CATEGORY_FOR_BUILDING, crew_needed, parse_personnel, trainings_for
        if not self._due():
            return {}
        manager = self.manager
        by_building = {}
        for v in vehicles:
            by_building.setdefault(v["building_id"], []).append(v)
        demand, gaps = {}, set()
        short = {i for ids, amount in manager.shortages.demand().values() if amount > 0 for i in ids}
        for b in buildings:
            category, school = CATEGORY_FOR_BUILDING.get(b["building_type"], (None, None))
            owned = [v for v in by_building.get(b["id"], []) if v["vehicle_type"] in manager.vehicle_types]
            if not category or not owned:
                continue
            needs = self._station_needs(b, owned, crew_needed(owned, manager.vehicle_types), category, trainings_for, short)
            if needs:
                manager.people[b["id"]] = parse_personnel(
                    manager.api.get_html(f"/buildings/{b['id']}/schooling_personal_select"))
            for key, (gap, reserve) in needs.items():
                demand.setdefault((school, key), []).append((b["id"], gap + reserve))
                if gap:
                    gaps.add(key)
        demand = {k: needs for k, needs in demand.items() if k[1] in gaps or sum(m for _, m in needs) >= MIN_PEOPLE}
        manager.start_courses(demand, schools, keep_free=KEEP_FREE, limit=MAX_COURSES, first=gaps)
        if not manager.dry_run:
            self.path.write_text(json.dumps(time.time()), encoding="utf-8")
        return {key: sum(m for _, m in needs) for (_, key), needs in demand.items()}
