"""
The game account the bot logs in with: stored in config/config.ini, entered on the dashboard's login page.

New credentials are only written to the file after the game accepted them. A rejected change of account
therefore leaves the old account working. The password is never logged and never sent back to the page.
"""
import configparser
import os
import shutil
import threading
import time

from . import accounts, activity, control
from .accounts import read_text as _read_text, set_values
from .paths import ACCOUNT, CONFIG_EXAMPLE_FILE, CONFIG_FILE, RUNTIME_DIR
from .session import LoginRejected

MAX_LENGTH = 200
# measurements and plans that belong to one account; wrong for another one (it would buy the wrong things)
ACCOUNT_FILES = ("alliance_needs.json", "builds.json", "classroom_fill.json", "courses_waiting.json", "no_target.json", "own_use.json", "purchases.json", "rewards.json",
                 "shortages.json", "trainings_pending.json", "upgrade_last_run.json", "vehicle_plans.json")

_lock = threading.Lock()
PLAYER_FILE = "player_id.txt"  # in the runtime folder of each account

_pending = None   # (email or player name, password) entered on the page, until the game accepted or refused them
_error = None     # shown on the login page
_refused = False  # the stored credentials do not work any more, wait for new ones
_active = False   # a bot is running that will use what is entered
changed = threading.Event()  # new credentials were entered: end the running session


def load_config(path=None):
    """The configuration; a missing file is created from the template, without credentials."""
    path = path or CONFIG_FILE
    if not path.exists():
        shutil.copyfile(CONFIG_EXAMPLE_FILE, path)
    config = configparser.ConfigParser()
    config.read_string(_read_text(path))
    return config


def stored(path=None):
    """(email, password) from the file, None if one of them is empty."""
    config = load_config(path)

    def value(key):
        try:
            return config.get("DEFAULT", key, fallback="").strip()
        except configparser.InterpolationError:  # a single % typed in by hand
            return config.get("DEFAULT", key, raw=True).strip()
    result = value("email"), value("password")
    return result if all(result) else None


def _store(email, password, path=None):
    path = path or CONFIG_FILE
    text = set_values(_read_text(path), {"password": password, "email": email})
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def used_by(email, others):
    """The number of the account in `others` that uses this e-mail or player name, None if there is none."""
    for n in others:
        known = stored(accounts.config_file(n)) if n != ACCOUNT else None
        if known and known[0].casefold() == email.casefold():
            return n
    return None


def _player(n):
    """Player number account n was last logged in with, None if not known."""
    try:
        return int((accounts.runtime_file(n, PLAYER_FILE) if n != ACCOUNT else RUNTIME_DIR / PLAYER_FILE).read_text())
    except (OSError, ValueError):
        return None


def _masked(email):
    """'j•••@example.org' or 'D•••' for a player name, enough to recognise the account."""
    name, at, domain = email.partition("@")
    return f"{name[:1]}•••{at}{domain}"


def status():
    """For the dashboard: state 'needed' (show the login page), 'checking' or 'ok'."""
    with _lock:
        pending, error, refused = _pending, _error, _refused
    current = stored()
    state = "checking" if pending else "needed" if refused or not current else "ok"
    return {"state": state, "error": error, "account": _masked((pending or current or ("",))[0]) if pending or current else None}


def overview():
    """All accounts for the dashboard: number, address, port and what their bots are doing."""
    result = []
    for n in accounts.slots():
        state, known = accounts.state(n), stored(accounts.config_file(n))
        result.append({"n": n, "account": _masked(known[0]) if known else None, "port": accounts.port(n),
                       "status": state["status"], "red": (state.get("missions") or {}).get("red", 0)})
    return {"current": ACCOUNT, "max": accounts.MAX_ACCOUNTS, "accounts": result}


def submit(email, password):
    """Takes over credentials from the login page; ValueError with the reason if they cannot be right."""
    global _pending, _error
    if not isinstance(email, str) or not isinstance(password, str):
        raise ValueError("Bitte E-Mail oder Spielername und Passwort eingeben.")
    email = email.strip()
    if not email or not password:
        raise ValueError("Bitte E-Mail oder Spielername und Passwort eingeben.")
    if max(len(email), len(password)) > MAX_LENGTH or not (email + password).isprintable():
        raise ValueError("E-Mail, Spielername oder Passwort enthält ungültige Zeichen.")
    if password != password.strip():
        raise ValueError("Das Passwort beginnt oder endet mit einem Leerzeichen.")
    if not _active:
        raise ValueError("Der Bot läuft nicht. Starte ihn über das Symbol „Leitstelle Autopilot“.")
    taken = used_by(email, accounts.slots())
    if taken:  # two bots on one account would alarm everything twice
        raise ValueError(f"Mit diesen Zugangsdaten läuft schon Account {taken}.")
    with _lock:
        _pending, _error = (email, password), None
        changed.set()


def _wait(stop):
    """The credentials to use next; waits for the login page while there are none. None = stop."""
    announced = 0
    while not stop():
        with _lock:
            changed.clear()
            current = _pending or (None if _refused else stored())
        if current:
            return current
        if time.time() - announced > 30:  # keeps the dashboard from calling the bot dead
            announced = time.time()
            activity.set_state(status="login")
        changed.wait(1)
    return None


def accepted(credentials, player=None):
    """
    The game let us in: store new credentials and put the old account's measurements aside.
    player: the player's number; tells one account from another even if one uses the e-mail and one the player name
    """
    global _pending, _error, _refused
    with _lock:
        new = credentials == _pending
        taken = next((n for n in accounts.slots() if (n != ACCOUNT if new else n < ACCOUNT) and player and _player(n) == player), None)
        if taken:  # two bots on one account would alarm everything twice
            raise LoginRejected(f"Mit diesem Spieler läuft schon Account {taken}.")
        before = _player(ACCOUNT)
        if player:
            (RUNTIME_DIR / PLAYER_FILE).write_text(str(player))
        if not new:
            return
        old = stored()
        if old and (before != player if before and player else old[0].casefold() != credentials[0].casefold()):
            _put_aside()
        _store(*credentials)
        _pending, _error, _refused = None, None, False
    activity.log("info", "Anmeldung erfolgreich, Zugangsdaten gespeichert")


def _put_aside():
    folder = RUNTIME_DIR / time.strftime("konto_alt_%Y%m%d_%H%M%S")
    for name in ACCOUNT_FILES:
        if (RUNTIME_DIR / name).exists():
            folder.mkdir(exist_ok=True)
            os.replace(RUNTIME_DIR / name, folder / name)
    control.update({"dry_run": True})  # nothing is bought on the new account until the player wants it
    activity.log("info", "Anderes Konto: Der Ausbau wird vorerst nur geplant")


def _rejected(credentials, reason):
    """True if these were newly entered credentials (then ask again at once), False for the stored ones."""
    global _pending, _error
    with _lock:
        if _pending is None:
            return False
        if credentials == _pending:  # else something newer was entered meanwhile
            _pending, _error = None, reason
        return True


def refuse_stored(reason):
    """The stored credentials were refused repeatedly: wait for new ones instead of ending the bot."""
    global _error, _refused
    with _lock:
        _error, _refused = reason, True


def run(session, stop):
    """Calls session(email, password) and again after every change of account, until it ends on its own."""
    global _active
    _active = True
    while True:
        credentials = _wait(stop)
        if credentials is None:
            return
        taken = used_by(credentials[0], [n for n in accounts.slots() if n < ACCOUNT])
        if taken:  # typed into the file by hand
            refuse_stored(f"Mit diesen Zugangsdaten läuft schon Account {taken}.")
            continue
        try:
            session(*credentials)
        except LoginRejected as error:
            if not _rejected(credentials, str(error)):
                raise
            continue
        if not changed.is_set():
            return
