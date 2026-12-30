"""
What an account of a given size needs. The game sends missions by the number of stations: with two fire stations the
first ones ask for an ELW 1, with three for a turntable ladder and so on. The numbers come from the game's mission list
(https://www.leitstellenspiel.de/einsaetze.json, `prerequisites` and `requirements`, 30 Dec 2026).

As long as the vehicles for the present size are missing, another station would only bring missions nobody can finish.
"""
from .fleet import crew_needed

FIRE, RESCUE, POLICE = frozenset({0, 18}), frozenset({2, 20}), frozenset({6, 19})  # each with its small variant
ENGINES = {0, 1, 6, 7, 8, 9, 30, 37, 88, 89, 90, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 87, 121}

# stations, types to buy (best one first, the next ones need fewer people), types that count, from how many of these
# stations on, how many: `each` per station or one more for every `every` stations
BASICS = [
    (FIRE, (0, 89, 23), ENGINES, 1, {"each": 2}),       # LF 20, MLF, TLF 16/45
    (RESCUE, (28,), {28}, 1, {"each": 2}),              # RTW
    (POLICE, (32,), {32, 95, 98, 103}, 1, {"each": 2}),  # FuStW
    (FIRE, (3,), {3}, 2, {"every": 5}),                 # ELW 1
    (FIRE, (30, 4), {30, 90, 4}, 3, {"every": 6}),      # HLF 20, RW
    (FIRE, (2,), {2}, 3, {"every": 6}),                 # DLK 23
    (FIRE, (5,), {5}, 8, {"every": 15}),                # GW-A
    (FIRE, (11, 13), {11, 13, 14, 15, 16}, 10, {"every": 15}),  # GW-L2-Wasser, SW 1000
    (FIRE, (10,), {10}, 10, {"every": 20}),             # GW-Öl
]
IDLE, NOT_READY = {1, 2}, 6  # status: free on the radio, at the station; out of service
ENOUGH_IDLE = 0.35  # with more than that share free, another one of the kind would only stand around

# From how many stations on a noticeable part of the missions needs it; everything else from LATE stations on.
LATE = 25
EXTENSION_FROM = {"Höhenrettung": 0, "MEK: 2. Zug": 0, "Tierrettung": 5, "Autobahnpolizei": 10, "Kriminalpolizei": 10,
                  "Führung": 10, "Sanitätsdienst": 10, "Motorradstaffel": 12, "Diensthundestaffel": 12, "Bahnrettung": 15,
                  "Netzersatzanlage 50": 15, "Dienstgruppenleitung": 20}
SPECIAL_FROM = {25: 10, 12: 10, 17: 12, 11: 12, 29: 15, 15: 20, 21: 20}  # building type -> stations
# personnel category -> type of the school that offers its courses
SCHOOL_OF = {"Feuerwehr": 1, "Rettungsdienst": 3, "Wasserrettung": 3, "Polizei": 8, "THW": 10}


def _group(building):
    return next((g for g in (FIRE, RESCUE, POLICE) if building["building_type"] in g), None)


def is_basic(building):
    return _group(building) is not None


def _required(stations, start, rule):
    if stations < start:
        return 0
    return stations * rule["each"] if "each" in rule else 1 + stations // rule["every"]


def basics(buildings, vehicles):
    """[(stations, types to buy, needed, owned)] for the present number of stations."""
    result = []
    for group, options, counted, start, rule in BASICS:
        needed = _required(sum(_group(b) == group for b in buildings), start, rule)
        if needed:
            result.append((group, options, needed, sum(v["vehicle_type"] in counted for v in vehicles)))
    return result


def coverage(buildings, vehicles):
    """Share of the needed vehicles the account has, 1.0 = nothing is missing."""
    rows = basics(buildings, vehicles)
    needed = sum(n for _, _, n, _ in rows)
    return sum(min(n, owned) for _, _, n, owned in rows) / needed if needed else 1.0


def missing(buildings, vehicles):
    """[(stations, types to buy)], one entry per vehicle, the kind with the largest gap first."""
    gaps = [((owned + i) / needed, number, group, options)
            for number, (group, options, needed, owned) in enumerate(basics(buildings, vehicles)) for i in range(needed - owned)]
    return [(group, options) for _, _, group, options in sorted(gaps, key=lambda g: g[:2])]


def idle_share(vehicles, counted):
    """Share of the ready vehicles of these types that have nothing to do; 0.0 if the game does not say."""
    states = [v.get("fms_real") for v in vehicles if v["vehicle_type"] in counted and v.get("fms_real") != NOT_READY]
    return sum(s in IDLE for s in states) / len(states) if states else 0.0


def _extras(buildings, vehicles, types):
    """
    {stations: [[owned per needed one, type]]}: what spaces that are left over are filled with, the scarcest kind first.
    Only kinds that are mostly on the road: where many stand idle, a new station (more missions) helps more.
    """
    result = {}
    counts = {options: counted for _, options, counted, _, _ in BASICS}
    for group, options, needed, owned in basics(buildings, vehicles):
        known = [i for i in options if i in types]
        if known and idle_share(vehicles, counts[options]) < ENOUGH_IDLE:
            result.setdefault(group, []).append([owned / needed, known[0], 1 / needed])
    return result


def assign(buildings, vehicles, types):
    """
    ({building id: type it gets next}, [(stations, types)] without a parking space). One vehicle per station and run;
    spaces left over get what the account has the fewest of, measured by its size.
    """
    slots, free = {}, {}
    for b in buildings:
        if _group(b) and b.get("enabled", True):
            own = [v for v in vehicles if v["building_id"] == b["id"]]
            slots[b["id"]] = max(0, (b.get("level") or 0) + 1 - len(own))
            free[b["id"]] = b.get("personal_count", 0) - crew_needed(own, types)
    plan, no_space = {}, []
    by_id = {b["id"]: b for b in buildings}
    for group, options in missing(buildings, vehicles):
        options = [i for i in options if i in types]
        open_ones = [i for i, n in slots.items() if n > 0 and _group(by_id[i]) == group]
        if not options:
            continue
        if not open_ones:
            no_space.append((group, options))
            continue
        crew = lambda type_id: types[type_id]["staff"]["max"]
        first = [i for i in open_ones if i not in plan]
        if first:
            # a type some station has the people for, otherwise the one that needs the fewest (the station hires for it)
            ready = [(t, i) for t in options for i in first if free[i] >= crew(t)]
            chosen, station = ready[0] if ready else (min(options, key=crew), max(first, key=free.get))
            plan[station] = chosen
        else:
            station = open_ones[0]
        slots[station] -= 1
    planned = [{"building_id": i, "vehicle_type": t} for i, t in plan.items()]
    extras = _extras(buildings, vehicles + planned, types)
    for i, n in sorted(slots.items(), key=lambda s: -free[s[0]]):
        kinds = extras.get(_group(by_id[i]))
        if n > 0 and i not in plan and kinds:
            scarcest = min(kinds)
            plan[i] = scarcest[1]
            scarcest[0] += scarcest[2]
    return plan, no_space


def schools_for(vehicle_type):
    """School types the crew of this vehicle needs; empty if nobody needs a course."""
    return {SCHOOL_OF[c] for c, courses in ((vehicle_type.get("staff") or {}).get("training") or {}).items()
            if courses and c in SCHOOL_OF}


def can_train(vehicle_type, buildings, open_courses=()):
    """True if the crew needs no course, the account has a school for it or the alliance offers the courses right now."""
    needed = schools_for(vehicle_type)
    keys = {k for courses in ((vehicle_type.get("staff") or {}).get("training") or {}).values() for k in courses}
    if keys and keys <= {c["key"] for c in open_courses}:
        return True
    return not needed or bool(needed & {b["building_type"] for b in buildings})
