"""
Several game accounts on one computer: each has its own bot process with its own folder, dashboard port and lock.

Account 1 lies where the only account always was, the others in accounts/<n>. The bots know nothing of each
other; this module only reads what they write (state.json) and talks to their dashboards.
"""
import configparser
import json
import re
import shutil
import time
import urllib.request

from . import paths
from .session import acquire_lock

MAX_ACCOUNTS = 3
NEW_BROWSERS = 2      # working browsers of an added account, it shares the computer with the first one
NEW_RESERVE = 50_000  # credits kept by an added account, it starts small
SILENT_AFTER = 120    # seconds without a sign of life, same as in the dashboard
STOP_TIMEOUT = 120    # seconds a bot may take to finish its cycle
DEFAULT_PORT = 8765


def read_text(path):
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:  # saved by an old editor
        text = data.decode("cp1252")
    return text.replace("\r\n", "\n")


def set_values(text, values):
    """Replaces only the lines of these keys, so comments and all other settings stay as they are."""
    for key, value in values.items():
        line = f"{key} = {str(value).replace('%', '%%')}"
        text, found = re.subn(rf"(?mi)^{key}[ \t]*[=:].*$", lambda _: line, text, count=1)
        if not found:
            text = re.sub(r"(?m)^\[DEFAULT\][ \t]*$", lambda m: f"{m.group(0)}\n{line}", text, count=1)
    return text


def config_file(n):
    return paths.account_dir(n) / "config" / "config.ini"


def runtime_file(n, name):
    return paths.account_dir(n) / "runtime" / name


def _removed(n):
    return paths.account_dir(n) / "removed"


def _off(n):
    """Exists while the player has ended this bot but others go on: opening the application leaves it off."""
    return runtime_file(n, "off")


def slots():
    """Numbers of the accounts set up here; the first one always exists."""
    return [1] + [n for n in range(2, MAX_ACCOUNTS + 1) if config_file(n).exists() and not _removed(n).exists()]


def port(n):
    """Dashboard port: the one of the first account, then the following ones."""
    config = configparser.ConfigParser()
    if config_file(1).exists():
        config.read_string(read_text(config_file(1)))
    return config["DEFAULT"].getint("dashboard_port", fallback=DEFAULT_PORT) + n - 1


def url(n):
    return f"http://127.0.0.1:{port(n)}/"


def state(n):
    """What the bot last wrote about itself; status 'stopped' or 'stale' when it does not run."""
    found = None
    for attempt in range(5):
        try:
            found = json.loads(runtime_file(n, "state.json").read_text(encoding="utf-8"))
            break
        except PermissionError:  # Windows: just being replaced by the bot
            time.sleep(0.05 * (attempt + 1))
        except (OSError, ValueError):
            break
    if not isinstance(found, dict) or "status" not in found:
        return {"status": "stopped"}
    if found.get("status") != "stopped" and time.time() - (found.get("updated") or 0) > SILENT_AFTER:
        found["status"] = "stale"
    return found


def active(n):
    return state(n).get("status", "stopped") not in ("stopped", "stale")


def create():
    """Prepares the next free account and returns its number; the login page asks for the credentials."""
    sweep()
    free = [n for n in range(2, MAX_ACCOUNTS + 1) if not paths.account_dir(n).exists()]
    if not free:
        raise ValueError(f"Mehr als {MAX_ACCOUNTS} Accounts gehen nicht.")
    text = set_values(read_text(config_file(1)), {"email": "", "password": "", "parallel_browsers": NEW_BROWSERS, "dry_run": 1,
                                                  "credit_reserve": NEW_RESERVE})
    for name in ("config", "runtime"):
        (paths.account_dir(free[0]) / name).mkdir(parents=True)
    config_file(free[0]).write_text(text, encoding="utf-8")
    return free[0]


def mark_removed(n):
    """The credentials go at once, the rest when the bot has ended (sweep)."""
    if n not in range(2, MAX_ACCOUNTS + 1):
        raise ValueError("Der erste Account kann nicht entfernt werden.")
    _removed(n).touch()
    config_file(n).unlink(missing_ok=True)


def sweep():
    """Deletes the folders of removed accounts whose bot is gone."""
    for n in range(2, MAX_ACCOUNTS + 1):
        folder = paths.account_dir(n)
        if not _removed(n).exists():
            continue
        lock = acquire_lock(paths.lock_file(n))
        if not lock:
            continue
        lock.close()
        for name in ("config", "runtime"):
            shutil.rmtree(folder / name, ignore_errors=True)
        if not (folder / "config").exists() and not (folder / "runtime").exists():  # else a file is still in use
            _removed(n).unlink()
            shutil.rmtree(folder, ignore_errors=True)


def to_start():
    """The accounts to start with the application: all but those the player ended on their own."""
    return [n for n in slots() if not _off(n).exists()] or slots()


def started(n):
    _off(n).unlink(missing_ok=True)


def ended(n):
    """The player ended this bot. With the last one everything is off, then the next start brings all back."""
    if any(active(other) for other in slots() if other != n):
        _off(n).touch()
    else:
        for other in slots():
            started(other)


def request_stop(n, reason):
    """Asks the bot of another account to end after its cycle; False if it does not answer."""
    request = urllib.request.Request(url(n) + "api/stop", json.dumps({"reason": reason}).encode(), method="POST",
                                     headers={"X-Bot-Control": "1", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status == 200
    except OSError:
        return False


def stop_others(current, reason, sleep=time.sleep):
    """Ends all other bots and waits for them; returns their numbers."""
    others = [n for n in slots() if n != current and active(n) and request_stop(n, reason)]
    deadline = time.monotonic() + STOP_TIMEOUT
    while any(active(n) for n in others) and time.monotonic() < deadline:
        sleep(1)
    return others
