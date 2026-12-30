"""
All file locations in one place, independent of the directory the bot is started from.

Run from the source code everything lies in the project folder. The installed application (built with
installer/build.py) must not write into its own folder: settings and running data then lie in
%LOCALAPPDATA%\\Leitstelle Autopilot and survive updates.
"""
import os
import sys
from pathlib import Path

APP_NAME = "Leitstelle Autopilot"
INSTALLED = bool(getattr(sys, "frozen", False))  # running as the installed .exe
ROOT = Path(sys._MEIPASS) if INSTALLED else Path(__file__).resolve().parent.parent  # what comes with the bot
_LOCAL = os.environ.get("LOCALAPPDATA")
APP_DATA_DIR = Path(_LOCAL) / APP_NAME if _LOCAL else ROOT / "runtime"
USER_DIR = APP_DATA_DIR if INSTALLED else ROOT  # what the bot and the player write

DATA_DIR = ROOT / "data"             # master data, versioned

ACCOUNT_VARIABLE = "BOT_ACCOUNT"     # which account this process works for, see accounts.py
ACCOUNT = int(os.environ[ACCOUNT_VARIABLE]) if os.environ.get(ACCOUNT_VARIABLE) in ("2", "3") else 1


def account_dir(n):
    """Settings and running data of one account; the first one lies directly in USER_DIR."""
    return USER_DIR if n == 1 else USER_DIR / "accounts" / str(n)


def lock_file(n):
    """In a shared folder, so an installed bot and one from the source never run together."""
    return APP_DATA_DIR / ("bot.lock" if n == 1 else f"bot-{n}.lock")


RUNTIME_DIR = account_dir(ACCOUNT) / "runtime"   # written while the bot runs, not versioned

CONFIG_FILE = account_dir(ACCOUNT) / "config" / "config.ini"
CONFIG_EXAMPLE_FILE = ROOT / "config" / "config.example.ini"
SERVERS_FILE = ROOT / "config" / "server.ini"
VEHICLES_FILE = DATA_DIR / "vehicles.json"
MISSIONS_HISTORY_FILE = DATA_DIR / "missions_history.json"  # starting knowledge, never written by the bot

ACTIVITY_LOG_FILE = RUNTIME_DIR / "activity.jsonl"
STATE_FILE = RUNTIME_DIR / "state.json"
REAL_STATIONS_FILE = RUNTIME_DIR / "real_stations.json"  # (c) OpenStreetMap contributors, ODbL
CURRENT_VEHICLES_FILE = RUNTIME_DIR / "vehicles.json"  # fetched list, see vehicle_data.py
AREA_FILE = RUNTIME_DIR / "area.json"  # main area for the map of the dashboard
ZONE_FILE = RUNTIME_DIR / "zone.json"  # how far the building zone has grown
LEARNED_MISSIONS_FILE = RUNTIME_DIR / "missions_learned.json"
GAME_CATALOG_FILE = RUNTIME_DIR / "game_catalog.json"  # known kinds of buildings, see unknown.py
OWN_USE_FILE = RUNTIME_DIR / "own_use.json"  # see own_use.py
SOLVED_FILE = RUNTIME_DIR / "solved.json"  # signs that an error is gone, see error_status.py
SHORTAGES_FILE = RUNTIME_DIR / "shortages.json"
NO_TARGET_FILE = RUNTIME_DIR / "no_target.json"  # see first_needs.py
ALLIANCE_NEEDS_FILE = RUNTIME_DIR / "alliance_needs.json"  # see alliance_needs.py
TRAININGS_PENDING_FILE = RUNTIME_DIR / "trainings_pending.json"
LOCK_FILE = lock_file(ACCOUNT)
NOTIFIED_FILE = USER_DIR / "runtime" / "update_notified.txt"  # shared: a new version is announced once, not per account

for _folder in (RUNTIME_DIR, CONFIG_FILE.parent, NOTIFIED_FILE.parent, APP_DATA_DIR):
    _folder.mkdir(parents=True, exist_ok=True)
