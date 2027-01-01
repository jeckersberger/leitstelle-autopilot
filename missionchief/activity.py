"""
Append-only activity log (one JSON object per line) plus a small live-state snapshot.
Every module reports what it did here; the dashboard reads both files.
"""
import json
import os
import sys
import threading
import time
import traceback

from .paths import ACTIVITY_LOG_FILE, RUNTIME_DIR, STATE_FILE
from .version import VERSION

LOG_FILE = str(ACTIVITY_LOG_FILE)
STATE_FILE = str(STATE_FILE)
MAX_LINES_KEPT = 60000  # a busy day has 25000
MAX_ERRORS_KEPT = 200   # they stay longer than the rest
MAX_TRACE = 3000  # characters, the end says most
BOT_LOG = RUNTIME_DIR / "bot.log"  # everything the bot prints, see launcher.py
LINES_BEFORE = 12  # of it that are kept with an error

_lock = threading.Lock()
_state = {"started": time.time(), "status": "starting", "counters": {}}


def _ensure_dir():
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)


def _last_lines():
    """What the bot printed just now; nothing if it writes to a console."""
    try:
        if time.time() - BOT_LOG.stat().st_mtime > 300:
            return []
        with open(BOT_LOG, "rb") as file:
            file.seek(max(0, file.seek(0, os.SEEK_END) - 4000))
            lines = file.read().decode("utf-8", "replace").splitlines()[1:]
    except OSError:
        return []
    return [line[:200] for line in lines if line.strip()][-LINES_BEFORE:]


def log(kind, message, **data):
    """
    kind: short category, e.g. 'alarm', 'sprechwunsch', 'event_item', 'training',
          'classroom', 'school', 'hire', 'purchase', 'reward', 'error', 'info'
    An error also gets the last lines of the bot's output and, while an exception is handled, the place in the code:
    for the report (error_report.py).
    """
    if kind == "error":
        data["version"] = VERSION
        before = _last_lines()
        if before:
            data["log"] = before
        if sys.exc_info()[0]:
            data.setdefault("trace", traceback.format_exc()[-MAX_TRACE:])
    entry = {"ts": time.time(), "kind": kind, "msg": message}
    if data:
        entry["data"] = data
    with _lock:
        _ensure_dir()
        with open(LOG_FILE, "a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        counters = _state["counters"]
        counters[kind] = counters.get(kind, 0) + 1
    return entry


def set_state(**values):
    """Live values for the dashboard (credits, mission counts, shortages, ...)."""
    with _lock:
        _state.update(values)
        _state["updated"] = time.time()
        _ensure_dir()
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as file:
            json.dump(_state, file, ensure_ascii=False)
        # Windows refuses the replace while another process (dashboard) has the file open
        for attempt in range(5):
            try:
                os.replace(tmp, STATE_FILE)
                return
            except PermissionError:
                time.sleep(0.05 * (attempt + 1))
        # still locked: skip this snapshot, the next set_state writes a fresh one


def read_recent(limit=300):
    """Newest entries first."""
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as file:
            lines = file.readlines()
    except FileNotFoundError:
        return []
    if len(lines) > MAX_LINES_KEPT:  # keep the file from growing forever
        with _lock, open(LOG_FILE, "w", encoding="utf-8") as file:
            keep = MAX_LINES_KEPT // 2
            errors = [line for line in lines[:-keep] if '"kind": "error"' in line]
            file.writelines(errors[-MAX_ERRORS_KEPT:] + lines[-keep:])
    result = []
    for line in reversed(lines[-limit:]):
        try:
            result.append(json.loads(line))
        except ValueError:
            continue
    return result


def read_state():
    """The last live-state snapshot, {} if there is none yet."""
    for attempt in range(5):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as file:
                return json.load(file)
        except PermissionError:  # Windows: just being replaced by set_state
            time.sleep(0.05 * (attempt + 1))
        except (FileNotFoundError, ValueError):
            break
    return {}
