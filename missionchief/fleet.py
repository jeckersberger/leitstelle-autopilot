"""
Cheap game-wide lookups that save page loads:
which vehicle types are free right now, and what a mission type pays on average.
"""
import json
import time
from collections import Counter

from .paths import RUNTIME_DIR

FREE_STATES = {1, 2}  # FMS 1 = frei auf Funk, 2 = frei auf Wache
STATUS_SPRECHWUNSCH = 5  # FMS 5 = Sprechwunsch (patient/prisoner waiting for transport)
MISSION_TYPES_FILE = RUNTIME_DIR / "mission_types.json"
MISSION_TYPES_MAX_AGE = 24 * 3600


def free_by_type(vehicles):
    """
    {vehicle_type: number of vehicles that could be alarmed now} from /api/vehicles.
    assigned_personnel_count is ignored on purpose: it only counts people tied to a vehicle,
    the game also offers vehicles with 0 there and fills them from the station.
    """
    return Counter(v["vehicle_type"] for v in vehicles
                   if v.get("fms_real") in FREE_STATES)


def free_count(free, ids):
    return sum(free.get(i, 0) for i in ids)


def unserved_demand(demand, vehicles):
    """
    The measured demand without kinds of which enough vehicles stand idle right now: buying more would
    not help, they lack a trained crew or a towing vehicle. For purchases only, training still counts them.
    """
    free = free_by_type(vehicles)
    return {label: (ids, amount) for label, (ids, amount) in demand.items() if free_count(free, ids) < amount}


def load_mission_credits(api, path=MISSION_TYPES_FILE, now=None):
    """{mission_type_id (str): average credits}"""
    return _load_mission_types(api, path, now)["credits"]


def load_medical_types(api, path=MISSION_TYPES_FILE, now=None):
    """Ids of the ambulance missions that need no other vehicle (their patients ask after arrival)."""
    return set(_load_mission_types(api, path, now)["medical"])


def load_certain_patients(api, path=MISSION_TYPES_FILE, now=None):
    """{mission_type_id (str): patients the mission has for sure from the start}"""
    return _load_mission_types(api, path, now)["patients"]


def load_likely_patients(api, path=MISSION_TYPES_FILE, now=None):
    """{mission_type_id (str): patients the mission may have at most}"""
    return _load_mission_types(api, path, now)["likely"]


def load_expected_doctors(api, path=MISSION_TYPES_FILE, now=None):
    """{mission_type_id (str): emergency doctors (NEF) to expect for the certain patients}"""
    return _load_mission_types(api, path, now)["doctors"]


def _load_mission_types(api, path, now):
    """/einsaetze.json is large, so the few values needed are cached for a day."""
    now = now or time.time()
    try:
        with open(path, "r", encoding="utf-8") as file:
            cached = json.load(file)
        if now - cached.get("fetched", 0) < MISSION_TYPES_MAX_AGE:
            return {key: cached[key] for key in ("credits", "medical", "patients", "likely", "doctors")}
    except (FileNotFoundError, ValueError, KeyError):
        pass
    missions = api.get_json("/einsaetze.json")
    types = {"credits": {str(m["id"]): int(m.get("average_credits") or 0) for m in missions},
             "medical": [str(m["id"]) for m in missions if not m.get("requirements")
                         and (m.get("additional") or {}).get("filter_id") == "ambulance_station_missions"],
             "patients": {str(m["id"]): m["additional"]["possible_patient_min"] for m in missions
                          if (m.get("additional") or {}).get("possible_patient_min")
                          and not m["additional"].get("patient_at_end_of_mission")}}
    types["likely"] = {str(m["id"]): m["additional"]["possible_patient"] for m in missions
                       if (m.get("additional") or {}).get("possible_patient")
                       and not m["additional"].get("patient_at_end_of_mission")}
    chances = {str(m["id"]): (m.get("chances") or {}).get("nef") or 0 for m in missions}
    types["doctors"] = {mid: round(count * chances[mid] / 100) for mid, count in types["patients"].items()
                        if round(count * chances[mid] / 100)}
    with open(path, "w", encoding="utf-8") as file:
        json.dump({"fetched": now, **types}, file)
    return types


def crew_needed(building_vehicles, vehicle_types):
    """Seats of these vehicles."""
    return sum(vehicle_types.get(v["vehicle_type"], {}).get("staff", {}).get("max", 0) for v in building_vehicles)
