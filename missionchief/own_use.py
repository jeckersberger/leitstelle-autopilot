"""
How many vehicles of each type the player's own missions really used at the same time.
Vehicles own missions hardly ever need are kept back for them by this number instead of half the fleet
(see alliance_missions.py).
"""
import json
import os
import time
from collections import Counter

from . import problems
from .paths import OWN_USE_FILE

KEEP_HOURS = 72
ENOUGH_HOURS = 12  # measured hours before the numbers are trusted


def read(path=None):
    """{hour: {vehicle type: most at own missions at once in that hour}}"""
    try:
        with open(path or OWN_USE_FILE, encoding="utf-8") as file:
            return {int(hour): {int(t): int(n) for t, n in used.items()} for hour, used in json.load(file).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def at_missions(vehicles, mission_ids):
    """{vehicle type: number at (or on the way to) the given missions}"""
    return Counter(v["vehicle_type"] for v in vehicles
                   if v.get("target_type") == "mission" and str(v.get("target_id")) in mission_ids)


class OwnUse:
    """Measures every cycle, keeps one peak per hour and type."""
    def __init__(self, path=None):
        self.path = path or OWN_USE_FILE
        self.hours = read(self.path)

    def record(self, used, now=None):
        """used: result of at_missions. Writes only when something new was seen."""
        hour = int((now or time.time()) // 3600)
        known = self.hours.get(hour)
        peak = {t: max(n, (known or {}).get(t, 0)) for t, n in {**(known or {}), **used}.items()}
        if peak == known:
            return
        self.hours = {h: p for h, p in self.hours.items() if hour - KEEP_HOURS < h <= hour}
        self.hours[hour] = peak
        try:
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as file:
                json.dump(self.hours, file)
            os.replace(tmp, self.path)
        except OSError as e:  # the numbers in memory still count
            problems.caught("Fahrzeugnutzung speichern", e, step=False)

    def peaks(self, now=None):
        """{vehicle type: most used at once}, None while not measured long enough."""
        hour = int((now or time.time()) // 3600)
        recent = [p for h, p in self.hours.items() if hour - KEEP_HOURS < h <= hour]
        if len(recent) < ENOUGH_HOURS:
            return None
        result = Counter()
        for peak in recent:
            result |= Counter(peak)
        return result
