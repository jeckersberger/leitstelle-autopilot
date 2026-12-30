"""
Missions of other alliance members. They get two things:
- a guaranteed share, however many own missions are open: some of the places in every cycle and a part of
  each larger vehicle type, and
- beyond that whatever the player does not need right now. Of types own missions hardly ever use (RARE_UP_TO)
  only as many stay as were really used at once, and always one of all types that do the same job.
A mission that can be finished completely gets everything it lacks, down to KEEP_TO_FINISH of each type: it is over
soon and its vehicles come back, while half-served missions hold theirs for hours.
What other players have on the way there is not sent a second time (without_coming).
Every one of them gets at least one vehicle (a fire engine if nothing else is needed): only those who take part
are paid for it.
What is missing there does not count as a shortage (nothing is bought for it).
"""
import math
import re
import threading
from collections import Counter

from . import planned
from .own_use import at_missions
from .vehicle_manager import SUBSTITUTES

GUARANTEED_PLACES = 0.34   # of the missions opened per cycle
GUARANTEED_VEHICLES = 0.1  # of every vehicle type may always be out for the alliance ...
SCARCE_BELOW = 10          # ... but not of types the player owns fewer of
KEEP_SHARE = 0.5           # beyond the guaranteed share, at most this part of each type stays for own missions ...
PEAK_MARGIN = 1.2          # ... and no more than own missions ever used at once, with this margin
KEEP_AT_LEAST = 2
KEEP_TO_FINISH = 0.2       # of each type, stays for own missions when an alliance mission can be finished
RARE_UP_TO = 2             # never more than this many at own missions at once: rarely needed
KEEP_RTH = 3               # rescue helicopters that stay free when mass casualty missions get extra ones
KEEP_RARE = 1              # of all types that fit the same need
JOIN_WITH = [0, 1, 6, 7, 8, 9, 30, 37, 88, 89, 90]  # fire engines, no tankers
DRIVING, AT_SCENE = "mission_vehicle_driving", "mission_vehicle_at_mission"  # tables on the mission page
TYPES_JS = """return Array.from(document.querySelectorAll('#' + arguments[0] + ' a[vehicle_type_id]'))
    .map(function (a) { return parseInt(a.getAttribute('vehicle_type_id')); });"""
_lock = threading.Lock()  # the browsers work in parallel on the same stock


class Spare(dict):
    """{vehicle type: number the alliance may get now}; also knows the rare types and what is free."""
    def __init__(self, amounts=(), free=(), rare=()):
        super().__init__(amounts)
        self.free, self.rare = dict(free), set(rare)
        self.finish = {}  # {vehicle type: number that may go to missions finished with them}

    def limit(self, type_id, ids):
        """How many of the type may go: of rare ones KEEP_RARE stays among all types in `ids`."""
        amount = self.get(type_id, 0)
        if type_id in self.rare:
            amount = min(amount, sum(self.free.get(i, 0) for i in set(ids)) - KEEP_RARE)
        return max(0, amount)

    def take(self, type_id, amount):
        self[type_id] = max(0, self.get(type_id, 0) - amount)
        self.finish[type_id] = max(0, self.finish.get(type_id, 0) - amount)
        self.free[type_id] = self.free.get(type_id, 0) - amount


def spare_vehicles(vehicles, free, own_missions, alliance_ids=(), peaks=None):
    """
    {vehicle type: number the alliance may get now}: the surplus (none of a kind an own mission waits for)
    or what is left of the guaranteed share, whichever is more, and never more than are free.
    peaks: most vehicles per type at own missions at once (own_use.py), None = not known yet.
    """
    owned = Counter(v["vehicle_type"] for v in vehicles)
    helping = at_missions(vehicles, alliance_ids)
    at_own = at_missions(vehicles, {m.id for m in own_missions})
    wanted = {i for m in own_missions for ids, _ in m.unmet.values() for i in ids}
    spare = Spare(free=free)
    for type_id, count in free.items():
        keep = max(KEEP_AT_LEAST, math.ceil(owned[type_id] * KEEP_SHARE))
        if peaks is not None and peaks.get(type_id, 0) <= RARE_UP_TO:
            spare.rare.add(type_id)
            keep = min(keep, max(0, peaks.get(type_id, 0) - at_own[type_id]))
        elif peaks is not None:
            still_needed = math.ceil(peaks[type_id] * PEAK_MARGIN) - at_own[type_id]
            keep = min(keep, max(KEEP_AT_LEAST, still_needed))
        if type_id not in wanted:
            spare.finish[type_id] = max(0, count - max(1, math.ceil(owned[type_id] * KEEP_TO_FINISH)))
        surplus = count - keep
        if type_id in wanted:
            surplus = 0
        share = int(owned[type_id] * GUARANTEED_VEHICLES) if owned[type_id] >= SCARCE_BELOW else 0
        amount = min(count, max(surplus, share - helping[type_id]))
        if amount > 0:
            spare[type_id] = amount
    return spare


def free_helicopters(free):
    """Rescue helicopters that may go to mass casualty missions; KEEP_RTH stay for patients asking for one."""
    ids = SUBSTITUTES["RTH"]
    left = sum((free or {}).get(i, 0) for i in ids) - KEEP_RTH
    spare = Spare(free=free or {})
    for type_id in ids:
        spare[type_id] = max(0, min(left, spare.free.get(type_id, 0)))
        left -= spare[type_id]
    return spare


def wants_to_join(mission):
    """True for a mission of the alliance the player has no vehicle at, unless it only begins later."""
    return mission.alliance and mission.may_join and not mission.joined and not planned.can_wait(mission)


def can_give(needs, spare):
    """True if at least one vehicle for the needs {label: (ids, amount[, weight])} may be given away now."""
    return any(spare.limit(type_id, ids) and (not weight or weight[0](type_id, None) > 0)
               for ids, _, *weight in needs.values() for type_id in ids)


def _to_finish(needs, spare):
    """({vehicle type: number}, {label: usable types}) covering all needs from spare.finish, None if they cannot be."""
    left, usable = dict(spare.finish), {}
    for label, (ids, amount, *weight) in needs.items():
        usable[label] = []
        for type_id in ids:
            each = weight[0](type_id, None) if weight else 1
            if amount <= 0 or each <= 0 or not left.get(type_id):
                continue
            take = min(left[type_id], math.ceil(amount / each))
            left[type_id] -= take
            amount -= take * each
            usable[label].append(type_id)
        if amount > 0:
            return None
    return {i: n - left[i] for i, n in spare.finish.items() if n > left[i]}, usable


def can_finish(needs, spare):
    return bool(needs) and _to_finish(needs, spare) is not None


def give(needs, spare):
    """What an alliance mission gets of its needs: everything if that finishes it, else what may be given away."""
    with _lock:
        found = _to_finish(needs, spare)
        if found:
            for type_id, amount in found[0].items():
                spare.take(type_id, amount)
            return {label: (found[1][label], *spec[1:]) for label, spec in needs.items()}
    return limit_to_spare(needs, spare)


def nearly_done_first(mission, finishable=False):
    """
    Sort key: first where the player has no part yet (the nearest one first), then the ones that can be finished now, then the others, always
    those that lack the fewest vehicles first. Where the last try sent nothing comes last, longest waiting first: nobody blocks the others.
    """
    if wants_to_join(mission):
        return 0, mission.km or 0
    if mission.last_status == "error":
        return 3, mission.next_check
    return 1 if finishable else 2, sum(int(n) for n in re.findall(r"\b\d+(?=\s)", mission.list_missing.split("Uns fehlt")[0]))


def share_places(due, batch):
    """
    The missions to open this cycle from the sorted list `due`. The alliance has its guaranteed places; places one
    side does not use go to the other. Both are mixed evenly, own ones first, so that neither waits for the other.
    """
    own = [m for m in due if not m.alliance]
    alliance = [m for m in due if m.alliance]
    places = max(1, int(batch * GUARANTEED_PLACES))
    places = min(len(alliance), max(places, batch - len(own)))
    own, alliance = own[:batch - places], alliance[:places]
    mixed = [((i + 0.5) / len(part), n, m) for n, part in enumerate((own, alliance)) for i, m in enumerate(part)]
    return [m for _, _, m in sorted(mixed, key=lambda entry: entry[:2])]


def types_on_page(browser, *tables):
    """Counter {vehicle type: number} in these tables of the open mission page, vehicles of all players."""
    return Counter(t for table in tables for t in browser.execute_script(TYPES_JS, table) or [])


def without_coming(wanted, coming):
    """
    Dispatch needs {label: (ids, amount[, weight])} less what the vehicles on their way bring along. The game
    keeps listing them as missing until they arrive. A vehicle counts for one vehicle need (the one with the
    fewest alternatives first), but for its water and crew as well.
    """
    coming = Counter(coming)
    left, result = coming.copy(), dict(wanted)
    for label, (ids, amount, *weight) in sorted(wanted.items(), key=lambda item: len(set(item[1][0]))):
        if weight:
            amount -= sum(weight[0](type_id, None) * coming[type_id] for type_id in set(ids))
        else:
            for type_id in ids:
                used = min(amount, left[type_id])
                left[type_id] -= used
                amount -= used
        if amount > 0:
            result[label] = (ids, amount, *weight)
        else:
            del result[label]
    return result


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
                available = spare.limit(type_id, ids)
                if given >= amount or each <= 0 or not available:
                    continue
                take = min(available, math.ceil((amount - given) / each))
                spare.take(type_id, take)
                given += take * each
                usable.append(type_id)
            if usable:
                result[label] = (usable, min(amount, given), *weight)
    return result
