"""
Switches the dashboard can flip while the bot runs (stored in runtime/control.json):
  paused  - the main loop idles, nothing is opened or alarmed
  dry_run - expansion/training only plans (overrides config while set)
  alliance_missions - also work on missions of alliance members (on until switched off)
  belt_km - width of the strip around the main area the bot may build in (build_zone.py)
  credit_reserve - credits the bot never spends (overrides config while set)
  keep_profit - percent of the day's income that is never spent (balance.py)
  share_alliance - own missions are shared with the alliance (overrides verband_alert while set)
"""
import json
import os
import threading

from .paths import RUNTIME_DIR

CONTROL_FILE = str(RUNTIME_DIR / "control.json")
stop_requested = threading.Event()  # 'Bot beenden' in the dashboard: finish the cycle, then exit
ALLOWED = {"paused": bool, "dry_run": bool, "share_alliance": bool, "alliance_missions": bool, "belt_km": int,
           "credit_reserve": int, "keep_profit": int}
BELT_KM = range(2, 31)
RESERVE = range(0, 1_000_000_001)
PROFIT = range(0, 91)


def _valid(key, value):
    if key == "belt_km":
        return type(value) is int and value in BELT_KM
    if key == "credit_reserve":
        return type(value) is int and value in RESERVE
    if key == "keep_profit":
        return type(value) is int and value in PROFIT
    return key in ALLOWED and isinstance(value, ALLOWED[key])


def read(path=None):
    """The stored switches; unknown keys and wrong types are ignored."""
    try:
        with open(path or CONTROL_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
    except (FileNotFoundError, ValueError):
        return {}
    return {k: v for k, v in data.items() if _valid(k, v)}


def update(changes, path=None):
    """Validates and merges changes; unknown keys or wrong types raise ValueError."""
    for key, value in changes.items():
        if not _valid(key, value):
            raise ValueError(f"not allowed: {key}={value!r}")
    path = path or CONTROL_FILE
    data = read(path)
    data.update(changes)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as file:
        json.dump(data, file)
    os.replace(tmp, path)
    return data
