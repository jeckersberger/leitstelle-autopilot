"""
What the dashboard shows about the building zone: the own buildings, which of them make up the main area
(placement.py) and which stations are still to be built before the zone grows (build_zone.py).
"""
import json
import os
import threading
import time

from . import build_zone, placement, real_stations
from .paths import AREA_FILE
from .station_builder import KINDS

FIELDS = ("building_type", "latitude", "longitude", "caption")


def save(buildings, path=None):
    """Keeps the buildings for view(); called by the bot, the dashboard cannot ask the game."""
    path = str(path or AREA_FILE)
    placed = [{k: b.get(k) for k in FIELDS} for b in buildings if b.get("latitude") is not None]
    with open(path + ".tmp", "w", encoding="utf-8") as file:
        json.dump({"ts": time.time(), "buildings": placed}, file, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def _buildings(path):
    try:
        with open(path or AREA_FILE, "r", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return {"ts": 0, "buildings": []}


def prepare(belt_km):
    """Loads the real stations for a new width right away, in the background; the building step needs them too."""
    buildings, zone = _buildings(None)["buildings"], build_zone.read(belt_km)
    if buildings:
        threading.Thread(target=real_stations.load, args=(buildings, None, belt_km * zone["strips"], zone["core"]),
                         daemon=True, name="real-stations").start()


def view(belt_km, path=None):
    """
    The zone with this width of a strip, None without buildings. open: stations still missing in the zone,
    None while the real stations of the region are not loaded; built: own stations of the
    same kinds in the zone.
    """
    data = _buildings(path)
    buildings = data["buildings"]
    core = placement.core_area(buildings)
    if not core:
        return None
    zone = build_zone.read(belt_km)
    reach, area = belt_km * zone["strips"], placement.main_area(buildings, zone["core"])
    main, kinds = set(area.main), {t for kind in KINDS for t in kind[1]}
    known, missing = real_stations.cached(buildings, reach, area.main), None
    if known is not None:
        missing = []
        for building_type, same_kind, _, _, _ in KINDS:
            same = [s for s in known if s["type"] == building_type]
            missing += placement.open_sites(buildings, same_kind, placement.SAME_PLACE_KM, same, area, reach)
    return {"ts": data["ts"], "belt_km": belt_km, "strips": zone["strips"], "grown": build_zone.grown_at(zone), "reach_km": reach, "center": {"lat": core[0], "lng": core[1]},
            "buildings": [[b["latitude"], b["longitude"], (b["latitude"], b["longitude"]) in main, b["caption"] or ""] for b in buildings],
            "built": sum(1 for b in buildings if b["building_type"] in kinds and area.contains(b["latitude"], b["longitude"], reach)),
            "open": missing, "core": sorted(main), "can_grow": reach + belt_km <= build_zone.MAX_REACH_KM}
