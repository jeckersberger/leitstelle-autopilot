"""
The zone the bot may build in: a strip around the core, its width is set in the dashboard. Once every real fire, rescue
and police station in it is built (the ones the dashboard shows on the map), the next strip of the same width is added.

runtime/zone.json keeps the core and the number of strips. The core stays as it was when the width was set:
if it grew with every new station, the zone would creep outwards and never be full.
"""
import json
import time

from . import activity, placement
from .paths import ZONE_FILE

MAX_REACH_KM = 60  # drives get too long further out
NEW_FOR = 14 * 86400  # seconds an added strip is marked as new in the dashboard
FIRST = {"strips": 1, "grown": None, "core": None}


def read(belt_km):
    """{strips, grown, core} for this width; another width than the stored one starts again."""
    try:
        with open(ZONE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
        if data["belt_km"] == belt_km:
            core = data.get("core")
            return {"strips": max(1, int(data["strips"])), "grown": data.get("grown"), "core": core and [tuple(p) for p in core]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return dict(FIRST)


def _write(zone):
    with open(ZONE_FILE, "w", encoding="utf-8") as file:
        json.dump({"belt_km": placement.belt_km, **zone}, file)


def apply(belt_km):
    """Makes the zone of this width the one placement.py works with."""
    zone = read(belt_km)
    placement.belt_km, placement.strips, placement.fixed_core = belt_km, zone["strips"], zone["core"]


def fix_core(buildings):
    """Keeps today's core if there is none yet, or most of it is gone (other account, stations torn down)."""
    own = {(b["latitude"], b["longitude"]) for b in buildings if b.get("latitude") is not None}
    if not own or (placement.fixed_core and sum(p in own for p in placement.fixed_core) * 2 > len(placement.fixed_core)):
        return
    placement.fixed_core, placement.strips = None, 1
    placement.fixed_core = placement.main_area(buildings).main
    _write({**FIRST, "core": placement.fixed_core})


def grown_at(zone):
    """Time the outermost strip was added, None if none was added lately."""
    return zone["grown"] if zone["strips"] > 1 and time.time() - (zone["grown"] or 0) < NEW_FOR else None


def can_grow():
    return placement.reach_km() + placement.belt_km <= MAX_REACH_KM


def grow():
    """The zone is full: adds a strip. False if that would be too far out."""
    if not can_grow():
        return False
    placement.strips += 1
    _write({"strips": placement.strips, "grown": time.time(), "core": placement.fixed_core})
    activity.log("zone", f"Neuer Streifen freigegeben: Alle echten Wachen auf der Karte sind gebaut, die Randzone reicht jetzt {placement.reach_km()} statt "
                         f"{placement.reach_km() - placement.belt_km} km um den Kern")
    return True
