"""
The list of open missions, from the data the game's own map loads. The list shown on the start page is no reliable
source: depending on settings of the player the game fills it in later, or only with the entries visible on the screen.
"""
import html
import json
import re

from .utils import BASE_URL

OWN, ALLIANCE = "/map/mission_markers_own.js.erb", "/map/mission_markers_alliance.js.erb"
STATES = {0: "red", 1: "yellow", 2: "green"}
MISSING = (("vehicles", "Fehlende Fahrzeuge: "), ("personnel", "Fehlendes Personal: "), ("other", "Uns fehlt: "))

_START = re.compile(r"\bmList\s*=\s*\[")
_BETWEEN = re.compile(r"[\s,]*")
_INVOLVED = re.compile(r"\bmissionInvolved\((\d+), true\)")
_PATIENTS = re.compile(r"\bpatientMarkerAdd(?:Combined)?\(\s*(?=\{)")
_json = json.JSONDecoder()


def _missions(script):
    """The entries of `const mList = [{...},{...},];`. ValueError if the game sent something else (e.g. the login page)."""
    start = _START.search(script)
    if not start:
        raise ValueError("no mission data")
    found, position = [], start.end()
    while script[(position := _BETWEEN.match(script, position).end()):][:1] == "{":
        mission, position = _json.raw_decode(script, position)
        found.append(mission)
    if script[position:position + 1] != "]":
        raise ValueError("mission data incomplete")
    return found


def _patients(script):
    """{mission id: text} as the list shows it: the names and what they need, or a summary for many patients."""
    texts = {}
    for call in _PATIENTS.finditer(script):
        entry, _ = _json.raw_decode(script, call.end())
        if "errors" in entry:
            lines = [f"{entry['count']} Patienten", *(f"{n}x {text}" for text, n in (entry["errors"] or {}).items())]
        else:
            lines = [entry.get("name") or "", entry.get("missing_text") or ""]
        texts.setdefault(entry["mission_id"], []).extend(line for line in lines if line)
    return {mission_id: "\n".join(lines) for mission_id, lines in texts.items()}


def _missing(text):
    """'{"vehicles": "1 ELW 1", "other": "2400 l. Wasser"}' -> the lines of the list."""
    if not text:
        return ""
    try:
        parts = json.loads(text)
        return "\n".join([label + parts[key] for key, label in MISSING if parts.get(key)])
    except (ValueError, TypeError, AttributeError):
        return str(text)


def read(script, alliance):
    """The missions of one answer of the game, in the form of READ_MISSION_LIST_JS (mission_manager.py)."""
    patients, involved = _patients(script), {int(i) for i in _INVOLVED.findall(script)}
    return [{
        "href": f"{BASE_URL}/missions/{m['id']}",
        "type_id": None if m.get("mtid") is None else str(m["mtid"]),
        "position": [m.get("latitude"), m.get("longitude")],
        "alliance": alliance,
        "planned": bool(m.get("sw")),
        "joined": m["id"] in involved,
        "starts": int(m["sw_start_date"]) / 1000 if m.get("sw_start_date") and (m.get("sw_start_in") or 0) >= 0 else None,
        "name": html.unescape(", ".join(filter(None, (m.get("caption"), m.get("address"))))),
        "state": STATES.get(m.get("vehicle_state"), "unknown"),
        "missing": _missing(m.get("missing_text")),
        "patients": patients.get(m["id"], ""),
    } for m in _missions(script)]


def load(api, with_alliance=True):
    """All open missions; an exception if the game did not send them."""
    missions = read(api.get_html(OWN), alliance=False)
    return missions + (read(api.get_html(ALLIANCE), alliance=True) if with_alliance else [])
