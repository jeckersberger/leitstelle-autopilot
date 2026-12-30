"""
Scarce vehicles: a mission that needs more vehicles of a kind than the player owns can never be finished.
A vehicle waiting there is missing at the missions that could be finished with it, so it is not sent to such
a mission, and called back when it is already there and others need it.

Missions of the alliance that lack something the player does not own only keep one vehicle, for the share in the
pay. The others would stand there until another player brings what is missing. What the alliance has to gather
together (more than MASS_NEED of a kind) does not count as lacking.
"""
import time
from collections import Counter

from . import activity, planned
from .alliance_missions import JOIN_WITH

MASS_NEED = 10    # one mission asking for more of a kind than this ...
KEEP_BACK = 0.2   # ... leaves this part of the fleet at home
AT_SCENE = 4  # FMS 4 = am Einsatzort
STUCK_AFTER = 600  # seconds an alliance mission has to be red before vehicles are called back
MAX_CALLS = 20  # vehicles called back per cycle, one request each
RECENT_SECONDS = 180  # /api/vehicles still shows a called back vehicle at the scene for a while
_called = {}  # vehicle id -> time called back
_owned = None  # vehicle type -> number owned, refreshed from /api/vehicles every cycle


def set_fleet(vehicles):
    global _owned
    _owned = Counter(v["vehicle_type"] for v in vehicles)


def out_of_reach(ids, amount):
    """True if the player owns fewer than `amount` vehicles of these types (False while unknown)."""
    return _owned is not None and sum(_owned.get(i, 0) for i in ids) < amount


def beyond_fleet(needs, there=()):
    """True if a mission of the alliance lacks some vehicle the player does not have, besides those `there` already."""
    return any(amount <= MASS_NEED and out_of_reach(ids, amount + sum(there.count(i) for i in ids))
               for ids, amount in needs.values())


def stuck_at_alliance(missions, needs_of, vehicles, now=None):
    """[(mission, vehicle)]: all but one vehicle at alliance missions the fleet cannot finish. None where patients wait."""
    now, at_scene, result = now or time.time(), {}, []
    for v in vehicles:
        if v.get("target_type") == "mission":
            at_scene.setdefault(str(v.get("target_id")), []).append(v)
    for mission in missions:
        there = at_scene.get(mission.id, [])
        if (len(there) < 2 or not mission.alliance or mission.list_state != "red" or planned.can_wait(mission)
                or mission.list_patients or not mission.list_missing or now - (mission.red_since or 0) < STUCK_AFTER
                or any(v.get("fms_real") != AT_SCENE for v in there)
                or not beyond_fleet(needs_of(mission), [v["vehicle_type"] for v in there])):
            continue
        there.sort(key=lambda v: v["vehicle_type"] not in JOIN_WITH)  # a fire engine stays if there is one
        result += [(mission, v) for v in there[1:] if now - _called.get(v["id"], 0) >= RECENT_SECONDS]
    return result[:MAX_CALLS]


def most_for_one(ids, amount, free):
    """`amount` cut down so that a mass casualty mission leaves KEEP_BACK of these vehicles for the others."""
    if amount <= MASS_NEED or not free or _owned is None:
        return amount
    spare = sum(free.get(i, 0) for i in ids) - int(sum(_owned.get(i, 0) for i in ids) * KEEP_BACK)
    return min(amount, max(MASS_NEED // 2, spare))


def stranded(missions, needs_of, vehicles, free):
    """
    [(mission, vehicle)]: vehicles standing at a red mission that needs more of their kind than the player
    owns, while none is free and another mission waits for a number that could be sent.
    """
    at_mission = {}
    for v in vehicles:
        if v.get("fms_real") == AT_SCENE and v.get("target_type") == "mission":
            at_mission.setdefault(str(v.get("target_id")), []).append(v)
    result = []
    for mission in missions:
        there = at_mission.get(mission.id, [])
        if mission.list_state != "red" or planned.can_wait(mission) or not mission.list_missing or not there:
            continue
        for ids, missing in needs_of(mission).values():
            held = [v for v in there if v["vehicle_type"] in ids]
            if not held or any(free.get(i, 0) for i in ids) or not out_of_reach(ids, missing + len(held)):
                continue
            if any(other is not mission and set(other_ids) & set(ids) and not out_of_reach(other_ids, amount)
                   for other in missions for other_ids, amount in other.unmet.values()):
                result += [(mission, v) for v in held]
    return result


def call_back(api, pairs):
    """Calls the vehicles back; returns how many."""
    done, names = 0, {}
    for mission, vehicle in pairs:
        if time.time() - _called.get(vehicle["id"], 0) < RECENT_SECONDS:
            continue
        response = api.request(f"/vehicles/{vehicle['id']}/backalarm?return=mission_js")
        if 200 <= response["status"] < 400:
            done += 1
            _called[vehicle["id"]] = time.time()
            names.setdefault(mission.id, (mission, []))[1].append(vehicle.get("caption", "Fahrzeug"))
    for mission, called in names.values():
        what = called[0] if len(called) == 1 else f"{len(called)} Fahrzeuge"
        activity.log("recall", f"{what} zurückgerufen von {mission.title or mission.list_name or 'Einsatz'}: "
                               f"dort reicht der Fuhrpark nicht, andere Einsätze brauchen mehr", mission=mission.id)
    if done:
        print(f"Called back {done} vehicle(s) from missions the fleet cannot finish")
    return done
