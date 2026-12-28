"""
Checks GitHub for a newer version of the bot and installs it on request (button in the dashboard).

The check only runs `git fetch`; files change solely through install(), which fast-forwards to exactly
the version the dashboard showed. Own uncommitted changes or own commits are never overwritten.
The installed application has no git: there the same functions work with the releases (see releases.py).
"""
import os
import re
import subprocess
import sys
import threading
import time

from . import activity, notify, releases
from .paths import INSTALLED, ROOT, RUNTIME_DIR
from .version import VERSION

REMOTE, BRANCH = "origin", "main"
CHECK_INTERVAL = 24 * 3600  # besides the check at every start
MAX_CHANGES_SHOWN = 20
VERSION_FILE = "missionchief/version.py"
NOTIFIED_FILE = RUNTIME_DIR / "update_notified.txt"  # the last version announced, so a restart stays quiet
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_lock = threading.Lock()  # one git command sequence at a time
_status = {"checked": None, "available": False, "changes": [], "count": 0, "target": None,
           "version": VERSION, "new_version": None, "blocked": None, "error": None}
_release = None  # installed application: the newer release found by the last check
_setup = None    # ... and its downloaded setup file
restart_requested = threading.Event()  # the main loop ends its cycle and starts the new version


class UpdateError(Exception):
    """The update cannot be checked or installed; the text is shown in the dashboard."""


def _run(args, timeout=60):
    try:
        return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except FileNotFoundError:
        raise UpdateError("Git ist nicht installiert")
    except subprocess.TimeoutExpired:
        raise UpdateError("Zeitüberschreitung, GitHub antwortet nicht")


def _git(*args, timeout=60):
    """Output of a git command; never asks for a password, UpdateError if it fails."""
    result = _run(["git", "-c", "credential.interactive=false", "-c", "core.askPass=", *args], timeout)
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise UpdateError(lines[-1] if lines else f"git {args[0]} fehlgeschlagen")
    return result.stdout.strip()


def _blocked(target):
    """Why the update cannot simply be installed, None if it can."""
    if int(_git("rev-list", "--count", f"{target}..HEAD")):
        return "Hier gibt es eigene Commits, die nicht auf GitHub sind"
    if _git("status", "--porcelain", "--untracked-files=no"):
        return "Hier gibt es eigene, nicht gespeicherte Änderungen am Code"
    return None


def _version_of(commit):
    """The version number a commit carries, None if it has none (older than the numbering)."""
    try:
        match = re.search(r'VERSION = "(\d+(?:\.\d+){1,3})"', _git("show", f"{commit}:{VERSION_FILE}"))
    except UpdateError:
        return None
    return match.group(1) if match else None


def _announce(new_version, url):
    """One Windows notification and log entry per new version; commits without a new number stay quiet."""
    if not new_version or new_version == VERSION:
        return
    if NOTIFIED_FILE.exists() and NOTIFIED_FILE.read_text(encoding="utf-8").strip() == new_version:
        return
    NOTIFIED_FILE.write_text(new_version, encoding="utf-8")
    activity.log("info", f"Neue Version {new_version} auf GitHub verfügbar (installiert: {VERSION})")
    notify.show(f"Leitstellen-Bot: Version {new_version} ist da",
                f"Installiert ist {VERSION}. Das Update startest du im Dashboard.", url)


def status():
    """The result of the last check, for the dashboard."""
    return {**_status, "restarting": restart_requested.is_set()}


def check(url=None):
    """Asks GitHub for a new version and announces it (a click opens `url`); problems end up in status()['error'], nothing is raised."""
    if INSTALLED:
        return _check_release(url)
    with _lock:
        try:
            _git("fetch", "--quiet", REMOTE, BRANCH)
            target = _git("rev-parse", "FETCH_HEAD")
            changes = _git("log", "--format=%s", f"HEAD..{target}").splitlines()
            new_version = _version_of(target) if changes else None
            _status.update(checked=time.time(), available=bool(changes), count=len(changes),
                           changes=changes[:MAX_CHANGES_SHOWN], target=target, error=None,
                           new_version=new_version, blocked=_blocked(target) if changes else None)
            _announce(new_version, url)
        except (UpdateError, ValueError, OSError) as error:
            _status.update(checked=time.time(), error=str(error))
    return status()


def _check_release(url):
    global _release
    with _lock:
        try:
            _release = releases.latest()
            new = _release or {"version": None, "changes": []}
            _status.update(checked=time.time(), available=bool(_release), changes=new["changes"][:MAX_CHANGES_SHOWN],
                           target=new["version"], new_version=new["version"], error=None)
            _announce(new["version"], url)
        except (releases.ReleaseError, OSError) as error:
            _status.update(checked=time.time(), error=str(error))
    return status()


def _install_release(target):
    global _setup
    with _lock:
        if not _release or target != _release["version"]:
            raise UpdateError("Bitte zuerst neu nach Updates suchen")
        try:
            _setup = releases.download(_release)
        except releases.ReleaseError as error:
            raise UpdateError(str(error))
        _status.update(available=False, changes=[])
        restart_requested.set()
    activity.log("info", f"Update auf Version {target} geladen, es wird nach dem laufenden Durchlauf installiert")
    return status()


def finish():
    """Last step of the ending bot: starts the setup (True) or leaves the restart to main.py (False)."""
    if _setup:
        releases.run_setup(_setup)
    return bool(_setup)


def install(target):
    """
    Fast-forwards to `target` (the version shown in the dashboard) and requests a restart. If the new
    version cannot even be loaded, the old one is restored. Raises UpdateError with the reason.
    """
    if INSTALLED:
        return _install_release(target)
    with _lock:
        if restart_requested.is_set():
            raise UpdateError("Das Update ist schon installiert, der Bot startet gleich neu")
        if not _status["available"] or target != _status["target"]:
            raise UpdateError("Bitte zuerst neu nach Updates suchen")
        reason = _blocked(target)
        if reason:
            _status["blocked"] = reason
            raise UpdateError(reason)
        old = _git("rev-parse", "HEAD")
        new_packages = bool(_git("diff", "--name-only", old, target, "--", "requirements.txt"))
        _git("merge", "--ff-only", "--quiet", target)
        try:
            if new_packages:
                _python("-m", "pip", "install", "--quiet", "-r", "requirements.txt", timeout=300)
            _python("-c", "import main")  # only loads the modules, starts nothing
        except UpdateError as error:
            _git("reset", "--keep", old)
            activity.log("error", f"Update zurückgenommen, die neue Version startet nicht: {error}")
            raise UpdateError(f"Neue Version startet nicht, die alte läuft weiter ({error})")
        _status.update(available=False, count=0, changes=[], blocked=None)
        restart_requested.set()
    activity.log("info", "Update installiert, der Bot startet nach dem laufenden Durchlauf neu")
    return status()


def _python(*args, timeout=60):
    result = _run([sys.executable, *args], timeout)
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise UpdateError(lines[-1] if lines else "unbekannter Fehler")


def start(url=None):
    """Checks right away and then every CHECK_INTERVAL seconds in the background."""
    def loop():
        while not restart_requested.is_set():
            check(url)
            restart_requested.wait(CHECK_INTERVAL)
    threading.Thread(target=loop, daemon=True, name="updater").start()
