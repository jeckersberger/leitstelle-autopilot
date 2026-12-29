"""
Notices what the game asks for and the bot does not understand. The game is updated often; without a message
such a mission would just stay red. Everything lands as an error in the dashboard, each name once per start.

- texts of a mission: missing vehicles, personnel, material, completely new kinds of lines
- what patients ask for
- new kinds of buildings and extensions, compared with the list of the day before
"""
import json
import re
import threading
import time
import urllib.request

from . import activity
from .paths import GAME_CATALOG_FILE

BUILDINGS_SOURCE = "https://api.lss-manager.de/de_DE/buildings"
CLIENT = "vehicle-data/1.0"
MAX_AGE = 86400

_PEOPLE = re.compile(r"Feuerwehr(?:leute|mann|männer|frau)|GW-Wasserrettung|Polizist|THW|Rettungs(?:dienst|kr[aä]ft|sanit)"
                     r"|Reiterstaffel|Dekon-P|GW-Gefahrgut|Einsatzleiter 2|Betreuungshelfer|Verpflegungshelfer")
_MATERIAL = re.compile(r"Wasser|Sonderlöschmittel|Pumpenleistung|Feuerlöschpumpe")
_NOTICES = ("Gefangene sollen abtransportiert werden", "Sprechwunsch")  # handled elsewhere, contain no list
_AMOUNT = re.compile(r"^\d[\d.]*\s*x?\s+(?=\D)")

_reported = set()
_lock = threading.Lock()


def report(names, where, **data):
    """Logs every name that was not reported since the start."""
    for name in names:
        with _lock:
            if name in _reported:
                continue
            _reported.add(name)
        activity.log("error", f"Das Spiel verlangt etwas, das der Bot noch nicht kennt: {name} ({where})", name=name, **data)


def _items(payload):
    """'2 A, 1x B und 3 C' -> names without their amounts; commas inside brackets do not separate."""
    parts = re.split(r",(?![^(]*\))|\s+und\s+(?=\d)", payload)
    return [name for name in (_AMOUNT.sub("", p.strip(" .|")) for p in parts) if name]


def knows_text(name, find_vehicle):
    """True if a name reported before is understood now (find_vehicle as below)."""
    if re.match(r"Person(?:en)?\b|.*Ausbildung$", name):  # people: a vehicle found in the name proves nothing
        return bool(_PEOPLE.search(name))
    return bool(_PEOPLE.search(name) or _MATERIAL.search(name) or find_vehicle(name))


def in_missing_text(text, find_vehicle):
    """
    Names in the red box of a mission that the bot cannot serve; a line of a new kind is returned as a whole.
    find_vehicle: name -> vehicle type ids or None.
    """
    result = []
    for raw in (text or "").splitlines():
        line = " ".join(raw.split())
        if not line or any(notice in line for notice in _NOTICES):
            continue
        header, colon, payload = line.partition(":")
        if colon and "Fahrzeug" in header:
            result += [n for n in _items(payload) if not n.isdigit() and n not in _reported and not find_vehicle(n)]
        elif colon and "Personal" in header:
            result += [n for n in _items(payload) if not _PEOPLE.search(n)]
        elif colon and "fehlt" in header:
            result += [n for n in _items(payload) if not _MATERIAL.search(n)]
        else:
            result.append(line)
    return result


def _catalog(buildings):
    """{'b0': 'Feuerwache', 'b0e1': 'Rettungsdienst (Feuerwache)', ...}"""
    found = {}
    for number, building in buildings.items():
        found[f"b{number}"] = building["caption"]
        for i, extension in enumerate(building.get("extensions") or []):
            if isinstance(extension, dict) and extension.get("caption"):
                found[f"b{number}e{i}"] = f"{extension['caption']} ({building['caption']})"
    return found


def check_buildings(path=None, now=None):
    """Once a day: reports kinds of buildings and extensions that were not there before. The first list only counts as known."""
    path, now = path or GAME_CATALOG_FILE, now or time.time()
    try:
        known = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    if now - known.get("fetched", 0) < MAX_AGE:
        return []
    try:
        request = urllib.request.Request(BUILDINGS_SOURCE, headers={"User-Agent": CLIENT})
        with urllib.request.urlopen(request, timeout=20) as response:
            current = _catalog(json.load(response))
    except (OSError, ValueError, KeyError, AttributeError) as e:
        print(f"List of buildings not refreshed: {e}")
        return []
    before = known.get("names", {})
    new = sorted(set(current.values()) - set(before.values())) if before else []
    for name in new:
        activity.log("error", f"Neu im Spiel, der Bot nutzt es vielleicht noch nicht: {name}")
    path.write_text(json.dumps({"fetched": now, "names": {**before, **current}}, ensure_ascii=False), encoding="utf-8")
    return new
