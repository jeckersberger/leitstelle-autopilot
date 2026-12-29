"""
Finds out whether a logged error is still there. Nothing is repaired here, only checked:

- something unknown in the game: does the bot know the name now?
- a part of the bot that failed (`step`): did it run through several times since?
- a single action, e.g. a purchase: did the same action work later?
- a lost session: does the bot alarm again?
Without such a sign an error of an older version is 'unsure' and one of this version 'open'.
"""
import json
import re
import threading
import time
from contextlib import contextmanager
from functools import lru_cache

from . import activity
from .alerts import ALIASES, STACKING
from .paths import SOLVED_FILE
from .unknown import knows_text
from .version import VERSION

RUNS_NEEDED = 3  # a run may also succeed because it had nothing to do
OPEN, UNSURE, FIXED = "open", "unsure", "fixed"

_UNKNOWN = re.compile(r"das der Bot noch nicht kennt: (.+?) \((.*)\)$")
_RETRY = re.compile(r" - neuer Versuch in \d+ s$")
_NUMBERS = re.compile(r"\d[\d.,]*")
_lock = threading.Lock()


def _read():
    try:
        return json.loads(SOLVED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(solved):
    SOLVED_FILE.write_text(json.dumps(solved, ensure_ascii=False), encoding="utf-8")


def succeeded(name):
    """Remembers that the part of the bot called `name` ran through."""
    with _lock:
        solved = _read()
        solved.setdefault("runs", {})[name] = (solved.get("runs", {}).get(name, []) + [time.time()])[-RUNS_NEEDED:]
        _write(solved)


@contextmanager
def step(name, message=None):
    """Runs a part of the bot: an exception is logged as '<message> fehlgeschlagen', a success is remembered."""
    try:
        yield
    except Exception as e:
        activity.log("error", f"{message or name} fehlgeschlagen: {e}", step=name)
        return
    succeeded(name)


@lru_cache(maxsize=500)
def knows(name, where=""):
    """True if this version of the bot understands the name; asked once per start."""
    if where == "Patient":
        return ALIASES.get(name, name) in STACKING
    from .needs import vehicle_manager  # late: reads the vehicle data
    return knows_text(name, vehicle_manager.getID)


def group_key(message):
    """Errors with the same key are one: the name counts for something unknown, not the mission asking for it."""
    name = _UNKNOWN.search(message)
    return re.sub(r"^Personen\b", "Person", name.group(1)) if name else _RETRY.sub("", message)


def _same_action(error, entry):
    wanted = error["msg"].rsplit(" fehlgeschlagen (HTTP", 1)[0]
    return entry.get("kind") == error["data"]["action"] and \
        _NUMBERS.sub("", entry.get("msg", "")) == _NUMBERS.sub("", wanted)


def status(error, later, runs):
    """
    'open', 'unsure' or 'fixed' for the newest entry of an error.
    later: log entries written after it, runs: {step: times of the last successful runs}.
    """
    data, message = error.get("data", {}), error.get("msg", "")
    name = _UNKNOWN.search(message)
    if name:
        return FIXED if knows(data.get("name") or name.group(1), name.group(2)) else OPEN
    if data.get("step"):
        times = runs.get(data["step"], [])
        fixed = len(times) >= RUNS_NEEDED and times[0] > error["ts"]
    elif data.get("action"):
        fixed = any(_same_action(error, entry) for entry in later)
    elif message.startswith(("Sitzung beendet", "Bot beendet")):
        fixed = any(entry.get("kind") in ("alarm", "sprechwunsch") for entry in later)
    else:
        fixed = False
    if fixed:
        return FIXED
    return OPEN if data.get("version") == VERSION else UNSURE


def add_status(errors, entries):
    """
    Sets 'status' and, for fixed ones, 'fixed_in' (the version in which it was first seen as fixed).
    errors: from error_report.collect, entries: the log, newest first.
    """
    with _lock:
        solved = _read()
        versions, runs = solved.get("versions", {}), solved.get("runs", {})
        before = dict(versions)
        for error in errors:
            later = []
            for entry in entries:
                if entry.get("ts", 0) <= error["ts"]:
                    break
                later.append(entry)
            error["status"] = status(error, later, runs)
            if error["status"] == FIXED:
                error["fixed_in"] = versions.setdefault(group_key(error["msg"]), VERSION)
            else:
                versions.pop(group_key(error["msg"]), None)
        if versions != before:
            _write({**solved, "versions": dict(list(versions.items())[-200:])})
    return errors
