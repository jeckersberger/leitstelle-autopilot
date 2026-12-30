"""
Keeps the bot running on its own: login, checks whether the session still works, and a supervisor that
starts a fresh session after a crashed browser, a logout by the game or a lost internet connection.
"""
import os
import time

from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from . import activity
from .paths import LOCK_FILE
from .utils import wait_until

WAIT_BEFORE_RESTART = (30, 60, 120, 300, 600)  # seconds, longer after every failure in a row
STABLE_AFTER = 600        # a session that ran this long counts as a success
MAX_REJECTED_LOGINS = 3   # wrong password: do not keep trying


class SessionLost(Exception):
    """The session cannot go on (browser gone, logged out, too many errors in a row)."""


class LoginRejected(Exception):
    """The game refused e-mail, player name or password."""


def is_logged_in(browser):
    return bool(browser.find_elements(By.XPATH, "//a[contains(@href, '/users/sign_out')]")
                or browser.find_elements(By.CSS_SELECTOR, "#alliance_li.dropdown"))


def login(browser, base_url, username, password):
    """Logs in; LoginRejected for wrong credentials, SessionLost if the game does not answer properly."""
    browser.get(base_url + "/users/sign_in")
    WebDriverWait(browser, 20).until(EC.element_to_be_clickable((By.NAME, "commit")))
    browser.find_element(By.ID, "user_email").send_keys(username)
    browser.find_element(By.ID, "user_password").send_keys(password)
    browser.execute_script("arguments[0].click();", browser.find_element(By.NAME, "commit"))
    if wait_until(lambda: is_logged_in(browser), timeout=20):
        return
    if browser.find_elements(By.ID, "user_password"):
        raise LoginRejected("E-Mail/Spielername oder Passwort stimmt nicht.")
    raise SessionLost("Login ohne Ergebnis (Spiel nicht erreichbar?)")


def player_id(browser):
    """The number of the player logged in; the same for e-mail and player name. None if the page does not tell."""
    try:
        return int(browser.execute_script("return window.user_id"))
    except (TypeError, ValueError):
        return None


def check_browsers(browsers):
    """Raises SessionLost if one of the browsers no longer answers (a dead one would fail silently)."""
    for browser in browsers:
        try:
            browser.current_url
        except Exception as e:
            raise SessionLost(f"Browser antwortet nicht mehr ({type(e).__name__})")


def supervise(run_session, sleep=time.sleep, clock=time.time):
    """
    Calls run_session() until it returns normally (stopped on purpose). Any exception starts a new
    session after a pause; only a repeatedly refused login ends the bot.
    """
    failures = rejected = 0
    while True:
        started = clock()
        try:
            run_session()
            return True
        except Exception as e:
            if clock() - started >= STABLE_AFTER:
                failures = rejected = 0
            rejected = rejected + 1 if isinstance(e, LoginRejected) else 0
            reason = str(e).splitlines()[0] if str(e) else type(e).__name__
            if rejected >= MAX_REJECTED_LOGINS:
                activity.log("error", f"Bot beendet: {reason}")
                return False
            pause = WAIT_BEFORE_RESTART[min(failures, len(WAIT_BEFORE_RESTART) - 1)]
            failures += 1
            print(f"Session ended: {reason} - new session in {pause} s")
            activity.log("error", f"Sitzung beendet: {reason} - neuer Versuch in {pause} s")
            activity.set_state(status="restarting")
            sleep(pause)


def acquire_lock(path=LOCK_FILE):
    """Open file handle while this is the only running bot, None if another one runs (freed on exit or crash)."""
    handle = open(path, "a+")
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError:
        handle.close()
        return None
