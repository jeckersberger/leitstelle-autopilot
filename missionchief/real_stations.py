"""
Real stations around the player's own buildings, so that new ones are built where they stand in reality.

They come from OpenStreetMap ((c) OpenStreetMap contributors, ODbL) and are fetched once per map tile the
player builds in. The files stay on this computer: every player gets the stations of the own region. The map
service only learns the coarse tile (about 55 x 36 km), nothing about the account.
"""
import json
import math
import re
import time
import urllib.parse
import urllib.request

from . import activity, placement
from .error_status import succeeded
from .paths import REAL_STATIONS_FILE

SERVERS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
CLIENT = "osm-station-lookup/1.0"
STEP = "Echte Wachenstandorte"  # name for error_status.py
TILE = 0.5                # degrees
MAX_AGE = 60 * 86400      # seconds; then a tile is fetched again, new stations appear now and then
TIMEOUT = 60              # seconds per request
SAME_STATION_KM = 0.4     # the same kind this close is one station with several entries
MAX_NAME = 60
QUERY_VERSION = 3         # raised when more kinds are found: tiles fetched before are fetched again

QUERY = """[out:json][timeout:50][bbox:{box}];
(
 nwr["amenity"~"^(fire_station|police|rescue_station|hospital)$"];
 nwr["emergency"~"^(ambulance_station|water_rescue|mountain_rescue|disaster_response|air_rescue_service)$"];
 nwr["emergency_service"];
 nwr["name"~"Bergwacht|Wasserwacht|DLRG|Rettungswache|Technisches Hilfswerk|^THW|Bereitschaftspolizei|Rettungshund|Autobahnpolizei|Verkehrspolizei|Rotes Kreuz|^[BD]RK|Johanniter|Malteser|Arbeiter-Samariter|Luftrettungsstation|Luftrettung Station"];
);
out center tags;"""

_NO_STATION = re.compile(r"hütte|Kleider|Gebraucht|Alten|Senior|Pflege|heim\b|Museum|Jugend|Volksfest|Oktoberfest", re.I)
_NO_PLACE_IN_NAME = re.compile(r"(FF|Feuerwehr)?[ -]*(Geräte?haus|Feuerwehrgerätehaus|Feuerwehrhaus|Feuerwache)?|Wasserwacht|THW"
                               r"|DLRG|Bergwacht|Malteser Hilfsdienst( e\. ?V\.)?|Rettungswache|Polizei\w*")
# clinics without an emergency department
_NO_HOSPITAL = re.compile(r"Reha|Psych|Bezirksk|Health Clinic|Tagesklinik|Tierklinik|Tierärzt|Praxis|Kurklinik|Fachklinik|Schönheit|Ästheti|Augen|Zahn|Schlaf|Sucht|Hospiz|ehemalig"
                          r"|Ambulan|Medizinisches Versorgungszentrum|\bMVZ\b|Dialyse", re.I)
_OTHER_USE = {"kindergarten", "childcare", "social_facility", "pharmacy", "parking", "shelter"}


def building_type(tags):
    """Building type of the game for an OpenStreetMap entry, None if it is no station."""
    name, amenity = tags.get("name") or "", tags.get("amenity")
    if amenity == "hospital":
        return 4 if name and not _NO_HOSPITAL.search(name) and tags.get("emergency") != "no" else None
    if not name or amenity in _OTHER_USE or _NO_STATION.search(name):
        return None
    if amenity == "fire_station":
        return 0
    if amenity == "police":
        if re.search("Verkehrspoli|Autobahn", name):
            return 29
        if "Bereitschaftspolizei" in name:
            return 11
        return 6 if re.search("inspektion|wache|station|revier|kommissariat", name, re.I) else None
    if tags.get("emergency") == "air_rescue_service" or re.search("Luftrettungsstation|Luftrettung Station", name):
        return 5
    for pattern, kind in (("Rettungshund", 21), ("Wasserwacht|DLRG", 15), ("Bergwacht", 25), ("THW|Technisches Hilfswerk", 9),
                          ("Bereitschaft|Hilfsdienst|Rotkreuz|Unfall-Hilfe", 12)):
        if re.search(pattern, name):
            return kind
    return 2 if tags.get("emergency") == "ambulance_station" or amenity == "rescue_station" else None


def station_name(tags):
    """Readable name; the place is added where the entry is just called 'Feuerwehrhaus'."""
    name = re.sub(r"^Freiwillige Feuerwehr", "FF", re.sub(r"\s+", " ", tags["name"]).strip())
    place = tags.get("addr:suburb") or tags.get("addr:village") or tags.get("addr:city")
    return (f"{name} {place}" if place and _NO_PLACE_IN_NAME.fullmatch(name) else name)[:MAX_NAME]


def parse(elements):
    stations = []
    for element in elements:
        tags, spot = element.get("tags") or {}, element.get("center") or element
        kind = building_type(tags)
        if kind is not None and "lat" in spot and "lon" in spot:
            stations.append({"type": kind, "name": station_name(tags), "lat": round(spot["lat"], 5), "lng": round(spot["lon"], 5)})
    return stations


def fetch(tile):
    """Stations of one tile ('98_22' = south-west corner in steps of TILE); OSError/ValueError if no server answers."""
    south, west = (int(n) * TILE for n in tile.split("_"))
    data = urllib.parse.urlencode({"data": QUERY.format(box=f"{south},{west},{south + TILE},{west + TILE}")}).encode()
    error = None
    for server in SERVERS:
        try:
            request = urllib.request.Request(server, data=data, headers={"User-Agent": CLIENT})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                answer = json.load(response)
            if answer.get("remark"):  # e.g. a timeout on the server: the list is incomplete
                raise ValueError(answer["remark"])
            return parse(answer["elements"])
        except (OSError, ValueError, KeyError) as e:
            error = e
    raise OSError(f"Kartendienst nicht erreichbar ({error})")


def tiles_for(buildings, reach=None, core=None):
    """Tiles that touch the zone of this reach (km, by default the one in use) around the main areas."""
    reach, tiles = reach or placement.reach_km(), set()
    for lat, lng in placement.main_area(buildings, core).main:
        dlat = reach / 111.0
        dlng = reach / (111.0 * math.cos(math.radians(lat)))
        for y in range(math.floor((lat - dlat) / TILE), math.floor((lat + dlat) / TILE) + 1):
            for x in range(math.floor((lng - dlng) / TILE), math.floor((lng + dlng) / TILE) + 1):
                tiles.add(f"{y}_{x}")
    return sorted(tiles)


def _merge(tiles):
    """All stations without duplicates (a site on the border of two tiles, several entries for one station)."""
    result = []
    for station in (s for tile in tiles for s in tile["stations"]):
        if not any(o["type"] == station["type"] and abs(o["lat"] - station["lat"]) < 0.01 and placement._km(
                o["lat"], o["lng"], station["lat"], station["lng"]) < SAME_STATION_KM for o in result):
            result.append(station)
    return result


def _read(path):
    try:
        known = json.loads(path.read_text(encoding="utf-8"))
        return known if isinstance(known, dict) else {}
    except (OSError, ValueError):
        return {}


def cached(buildings, reach, core=None, path=None):
    """Like load(), but without asking the map service; None if a tile is not there yet."""
    known, wanted = _read(path or REAL_STATIONS_FILE), tiles_for(buildings, reach, core)
    return _merge([known[tile] for tile in wanted]) if all(tile in known for tile in wanted) else None


def load(buildings, path=None, reach=None, core=None):
    """
    Real stations around the buildings: [{type, name, lat, lng}]. Missing tiles are fetched and kept.
    None while a tile is missing: better wait for the next run than build at a made-up place.
    """
    path = path or REAL_STATIONS_FILE
    known = _read(path)
    wanted = tiles_for(buildings, reach, core)
    for tile in wanted:
        if tile in known and time.time() - known[tile]["ts"] < MAX_AGE and known[tile].get("version", 1) == QUERY_VERSION:
            continue
        try:
            stations = fetch(tile)
        except (OSError, ValueError) as e:
            if tile in known:
                continue  # an old list is good enough
            activity.log("error", f"Echte Wachenstandorte noch nicht geladen, neue Wachen warten: {e}", step=STEP)
            return None
        known[tile] = {"ts": time.time(), "version": QUERY_VERSION, "stations": stations}
        path.write_text(json.dumps(known, ensure_ascii=False), encoding="utf-8")
    succeeded(STEP)
    return _merge([known[tile] for tile in wanted])
