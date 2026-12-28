"""
Vehicle types of the game (name, price, crew, courses).

data/vehicles.json comes with the bot. The game gets new vehicles now and then, so the list is fetched again
once a week and kept in runtime/vehicles.json; a running bot uses it without a restart.
"""
import json
import time
import urllib.request

from .paths import CURRENT_VEHICLES_FILE, VEHICLES_FILE

SOURCE = "https://api.lss-manager.de/de_DE/vehicles"
CLIENT = "vehicle-data/1.0"
MAX_AGE = 7 * 86400
NEEDED = {"caption", "credits", "staff", "possibleBuildings"}


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return {}


def load():
    """{type id (str): data}: the fetched list, unless the one of a newer bot version knows more types."""
    shipped, fetched = _read(VEHICLES_FILE), _read(CURRENT_VEHICLES_FILE).get("types", {})
    return fetched if len(fetched) >= len(shipped) else shipped


def _usable(new, known):
    """A broken or shortened answer must never replace the list the bot works with."""
    return (isinstance(new, dict) and set(known) <= set(new) and all(k.isdigit() for k in new)
            and all(isinstance(v, dict) and NEEDED <= set(v) for v in new.values()))


def refresh():
    """Fetches the list if it is older than MAX_AGE; returns the names of new types. Errors: try again next time."""
    if time.time() - _read(CURRENT_VEHICLES_FILE).get("fetched", 0) < MAX_AGE:
        return []
    known = load()
    try:
        request = urllib.request.Request(SOURCE, headers={"User-Agent": CLIENT})
        with urllib.request.urlopen(request, timeout=20) as response:
            new = json.load(response)
    except (OSError, ValueError) as e:
        print(f"Vehicle list not refreshed: {e}")
        return []
    if not _usable(new, known):
        print("Vehicle list not refreshed: unexpected answer")
        return []
    with open(CURRENT_VEHICLES_FILE, "w", encoding="utf-8") as file:
        json.dump({"fetched": time.time(), "types": {k: new[k] for k in sorted(new, key=int)}}, file, ensure_ascii=False)
    return [new[k]["caption"] for k in sorted(set(new) - set(known), key=int)]
