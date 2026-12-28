"""
Where to build: in the main areas, where the player's buildings already stand close together, and in a
belt around them. Anything further out would spread the missions and make the drives too long. The belt
gets another strip when it is full (build_zone.py).

Main areas = spots with many own buildings nearby (relative to the densest spot); there can be several.

Core area = median centre of all own buildings with the radius that holds the nearest 80 %.
Buildings far away (outliers) neither move the centre nor widen the core.
"""
import math

CORE_SHARE = 0.8          # share of buildings that defines the core radius
GRID_KM = 1.5             # spacing of candidate points
MIN_STATION_GAP_KM = 4.0  # a new station only where no station of that kind is closer
SAME_PLACE_KM = 0.5       # an own station of the same kind this close to a real one stands for it
MIN_BUILDING_GAP_KM = 0.4 # computed sites: other kinds may be close, but not on top of each other
DENSE_KM = 4.0            # buildings within this distance count as neighbours
DENSE_SHARE = 1 / 3       # main area: at least this share of the neighbours of the densest spot
EXPAND_KM = 8             # width of the belt around the main areas that may be built up next

belt_km = EXPAND_KM       # width of one strip and number of strips in use, set by build_zone.py
strips = 1
fixed_core = None         # points of the main areas kept by build_zone.py, None: worked out from the buildings


def reach_km():
    """How far from the main areas may be built."""
    return belt_km * strips


def _km(lat1, lng1, lat2, lng2):
    x = math.radians(lng2 - lng1) * math.cos(math.radians((lat1 + lat2) / 2))
    y = math.radians(lat2 - lat1)
    return 6371 * math.hypot(x, y)


def _median(values):
    values = sorted(values)
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def core_area(buildings):
    """(lat, lng, radius_km) of the core area, None if there are no buildings."""
    points = [(b["latitude"], b["longitude"]) for b in buildings if b.get("latitude") is not None]
    if not points:
        return None
    lat = _median(p[0] for p in points)
    lng = _median(p[1] for p in points)
    distances = sorted(_km(lat, lng, p[0], p[1]) for p in points)
    radius = distances[max(0, math.ceil(len(distances) * CORE_SHARE) - 1)]
    return lat, lng, max(radius, GRID_KM)


def _candidates(lat, lng, radius_km):
    """Grid points (lat, lng, distance to the centre) inside the circle."""
    steps = int(radius_km // GRID_KM)
    dlat = GRID_KM / 111.0
    dlng = GRID_KM / (111.0 * math.cos(math.radians(lat)))
    for i in range(-steps, steps + 1):
        for j in range(-steps, steps + 1):
            c_lat, c_lng = lat + i * dlat, lng + j * dlng
            dist = _km(lat, lng, c_lat, c_lng)
            if dist <= radius_km:
                yield c_lat, c_lng, dist


def _nearest(lat, lng, buildings):
    return min((_km(lat, lng, b["latitude"], b["longitude"]) for b in buildings), default=float("inf"))


class MainArea:
    """The densely built areas; contains() tells whether a place may be built on."""
    def __init__(self, buildings, core=None):
        self.points = [(b["latitude"], b["longitude"]) for b in buildings if b.get("latitude") is not None]
        core = core or fixed_core
        if core:
            self.main = list(core)
            return
        densities = [self.density(*p) for p in self.points]
        threshold = DENSE_SHARE * max(densities, default=0)
        self.main = [p for p, d in zip(self.points, densities) if d >= threshold]

    def density(self, lat, lng):
        """Number of own buildings within DENSE_KM."""
        return sum(1 for p in self.points if _km(lat, lng, *p) <= DENSE_KM)

    def contains(self, lat, lng, reach=None):
        """True inside a main area or in the zone around it (reach in km, by default the one in use)."""
        reach = reach_km() if reach is None else reach
        return any(_km(lat, lng, *p) <= reach for p in self.main)


def main_area(buildings, core=None):
    return MainArea(buildings, core)


def station_site(buildings, same_kind_types, gap_km=MIN_STATION_GAP_KM):
    """
    Site for a new station of a kind (e.g. fire station types {0, 18}): the uncovered spot (no station of
    that kind within gap_km) closest to the centre, main areas and their belt only.
    Returns (lat, lng, distance_from_centre_km) or None if all of it is covered.
    """
    core = core_area(buildings)
    if not core:
        return None
    lat, lng, radius = core
    same_kind = [b for b in buildings if b["building_type"] in same_kind_types]
    area = main_area(buildings)
    best = None
    for c_lat, c_lng, dist in _candidates(lat, lng, radius + reach_km()):
        gap = _nearest(c_lat, c_lng, same_kind)
        if (gap < gap_km or _nearest(c_lat, c_lng, buildings) < MIN_BUILDING_GAP_KM
                or not area.contains(c_lat, c_lng)):
            continue
        if best is None or dist < best[2]:
            best = (c_lat, c_lng, dist)
    return best


def real_site(buildings, same_kind_types, min_gap_km, stations):
    """
    Real station (stations: [{lat, lng, name}] of one kind) that fills the largest gap in the allowed area.
    Other kinds may be next door, as in reality; min_gap_km is the distance to a station of the same kind.
    Returns (known, site): known = there are real stations of this kind in the area at all,
    site = (lat, lng, distance_from_centre_km, name) or None if all of them are covered.
    """
    core = core_area(buildings)
    if not core:
        return False, None
    area = main_area(buildings)
    inside = [s for s in stations if area.contains(s["lat"], s["lng"])]
    same_kind = [b for b in buildings if b["building_type"] in same_kind_types]
    best, best_gap = None, min_gap_km
    for s in inside:
        dist = _km(core[0], core[1], s["lat"], s["lng"])
        # without any station of the kind all gaps are infinite: then the one closest to the centre
        gap = _nearest(s["lat"], s["lng"], same_kind)
        if gap > best_gap or (gap == best_gap and best and dist < best[2]):
            best, best_gap = (s["lat"], s["lng"], dist, s["name"]), gap
    return bool(inside), best


def open_sites(buildings, same_kind_types, min_gap_km, stations, area, reach):
    """All sites real_site would pick one after the other in the zone of this reach, without building."""
    same_kind = [b for b in buildings if b["building_type"] in same_kind_types]
    gaps = [[_nearest(s["lat"], s["lng"], same_kind), s] for s in stations if area.contains(s["lat"], s["lng"], reach)]
    chosen = []
    while gaps:  # the largest gap first, as real_site does
        gap, site = max(gaps, key=lambda g: g[0])
        if gap <= min_gap_km:
            break
        chosen.append(site)
        gaps = [[min(g, _km(site["lat"], site["lng"], s["lat"], s["lng"])), s] for g, s in gaps if s is not site]
    return chosen


def central_site(buildings):
    """Site for buildings that serve everyone (schools): in the densest main area."""
    core = core_area(buildings)
    if not core:
        return None
    lat, lng, radius = core
    area = main_area(buildings)
    for c_lat, c_lng, dist in sorted(_candidates(lat, lng, radius), key=lambda c: (-area.density(c[0], c[1]), c[2])):
        if _nearest(c_lat, c_lng, buildings) >= MIN_BUILDING_GAP_KM:
            return c_lat, c_lng, dist
    return None
