"""
Fills the empty seats of a course: a course for two people occupies a classroom for days just like one for ten.

The seats go to stations that own vehicles needing this course, but only to people beyond the seats of all vehicles
there and beyond those another course still has to train, so no vehicle stays at home because of it.

A course that stays small anyway waits a while, so people who are missing elsewhere a little later can join.
"""
import json
import time

from .fleet import crew_needed
from .paths import RUNTIME_DIR

WAITING_FILE = RUNTIME_DIR / "courses_waiting.json"
SMALL = 5  # a course with fewer people waits ...
WAIT = 12 * 3600  # ... at most this long


def has_to_wait(key, people):
    """
    (True if the course should not start yet, True if it was the first time). Kept in a file, so a restart
    does not start the waiting time again.
    """
    now = time.time()
    try:
        waiting = {k: ts for k, ts in json.loads(WAITING_FILE.read_text(encoding="utf-8")).items() if now - ts < 2 * WAIT}
    except (OSError, ValueError, AttributeError):
        waiting = {}
    first = key not in waiting
    wait = people < SMALL and now - waiting.setdefault(key, now) < WAIT
    if not wait:
        waiting.pop(key, None)
    WAITING_FILE.write_text(json.dumps(waiting), encoding="utf-8")
    return wait, first


def extra_people(manager, key, school_type, seats, demand, taken, chosen):
    """
    {building id: [person ids]} for up to `seats` people.
    demand: all courses wanted in this run, taken: people already in a course, chosen: {building id: people of this course}
    """
    from .training_manager import CATEGORY_FOR_BUILDING, parse_personnel, trainings_for
    buildings, vehicles = manager.fleet
    by_building, reserved, stations = {}, {}, []
    for v in vehicles:
        by_building.setdefault(v["building_id"], []).append(v)
    for (_, course), needs in demand.items():
        for bid, missing in needs if course != key else ():
            reserved[bid] = reserved.get(bid, 0) + missing
    for b in buildings:
        category, school = CATEGORY_FOR_BUILDING.get(b["building_type"], (None, None))
        owned = by_building.get(b["id"], [])
        if school != school_type or not any(key in trainings_for(manager.vehicle_types.get(v["vehicle_type"], {}), category)
                                            for v in owned):
            continue
        away = sum(e["count"] for e in manager.pending if e["building"] == b["id"])
        spare = (b.get("personal_count", 0) - crew_needed(owned, manager.vehicle_types) - away
                 - reserved.get(b["id"], 0) - chosen.get(b["id"], 0))
        if spare > 0:
            stations.append((b["id"] not in chosen, -spare, b["id"]))
    result = {}
    for _, spare, bid in sorted(stations):
        if seats <= 0:
            break
        if bid not in manager.people:
            manager.people[bid] = parse_personnel(manager.api.get_html(f"/buildings/{bid}/schooling_personal_select"))
        picked = manager._pick_people(bid, key, min(seats, -spare), taken)
        if picked:
            result[bid] = picked
            seats -= len(picked)
    return result
