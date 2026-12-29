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
RUNTIME_DIR = USER_DIR / "runtime"   # written while the bot runs, not versioned

CONFIG_FILE = USER_DIR / "config" / "config.ini"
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
BALANCE_FILE = RUNTIME_DIR / "balance.json"  # credits over time, see balance.py
SHORTAGES_FILE = RUNTIME_DIR / "shortages.json"
TRAININGS_PENDING_FILE = RUNTIME_DIR / "trainings_pending.json"
LOCK_FILE = APP_DATA_DIR / "bot.lock"  # shared, so an installed bot and one from the source never run together

for _folder in (RUNTIME_DIR, CONFIG_FILE.parent, APP_DATA_DIR):
    _folder.mkdir(parents=True, exist_ok=True)
