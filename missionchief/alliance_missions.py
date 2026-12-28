"""
Missions of other alliance members. They get two things:
- a guaranteed share, however many own missions are open: some of the places in every cycle and a part of
  each larger vehicle type, and
- beyond that whatever the player does not need right now.
What is missing there does not count as a shortage (nothing is bought for it).
"""
import math
import threading
from collections import Counter

GUARANTEED_PLACES = 0.2    # of the missions opened per cycle
GUARANTEED_VEHICLES = 0.1  # of every vehicle type may always be out for the alliance ...
SCARCE_BELOW = 10          # ... but not of types the player owns fewer of
KEEP_SHARE = 0.5           # beyond the guaranteed share, this part of each type stays free for own missions
KEEP_AT_LEAST = 2
_lock = threading.Lock()  # the browsers work in parallel on the same stock


def spare_vehicles(vehicles, free, own_missions, alliance_ids=()):
    """
    {vehicle type: number the alliance may get now}: the surplus (none of a kind an own mission waits for)
    or what is left of the guaranteed share, whichever is more, and never more than are free.
    """
    owned = Counter(v["vehicle_type"] for v in vehicles)
    helping = Counter(v["vehicle_type"] for v in vehicles
                      if v.get("target_type") == "mission" and str(v.get("target_id")) in alliance_ids)
    wanted = {i for m in own_missions for ids, _ in m.unmet.values() for i in ids}
    spare = {}
    for type_id, count in free.items():
        surplus = count - max(KEEP_AT_LEAST, math.ceil(owned[type_id] * KEEP_SHARE))
        if type_id in wanted:
            surplus = 0
        share = int(owned[type_id] * GUARANTEED_VEHICLES) if owned[type_id] >= SCARCE_BELOW else 0
        amount = min(count, max(surplus, share - helping[type_id]))
        if amount > 0:
            spare[type_id] = amount
    return spare


def share_places(due, batch):
    """
    The missions to open this cycle from the sorted list `due`. The alliance has its guaranteed places, first
    in line so that own missions do not empty the garage before; places one side does not use go to the other.
    """
    own = [m for m in due if not m.alliance]
    alliance = [m for m in due if m.alliance]
    places = max(1, int(batch * GUARANTEED_PLACES))
    first, rest = alliance[:places], alliance[places:]
    return (first + own + rest)[:batch]


def limit_to_spare(wanted, spare):
    """
    Cuts dispatch needs {label: (ids, amount[, weight])} down to what may be given away and takes it out of
    `spare`, so several needs and missions of one cycle never hand out the same spare vehicles twice.
    """
    result = {}
    with _lock:
        for label, (ids, amount, *weight) in wanted.items():
            given, usable = 0, []
            for type_id in ids:
                each = weight[0](type_id, None) if weight else 1
                if given >= amount or each <= 0 or not spare.get(type_id):
                    continue
                take = min(spare[type_id], math.ceil((amount - given) / each))
                spare[type_id] -= take
                given += take * each
                usable.append(type_id)
            if usable:
                result[label] = (usable, min(amount, given), *weight)
    return result
