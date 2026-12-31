"""
Starts the bot like a normal Windows application: no console, the dashboard in its own window (pywebview).
Without that package the window is one of Edge or Chrome.

Closing the window does not stop the bot; opening the app again only brings the window back.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from . import accounts
from .account import load_config
from .paths import ACCOUNT, ACCOUNT_VARIABLE, APP_NAME, INSTALLED, ROOT, RUNTIME_DIR, account_dir

APP_FILE = ROOT / "Leitstelle.pyw"
ICON_FILE = ROOT / "missionchief" / "web" / "bot.ico"
LOG_FILE = RUNTIME_DIR / "bot.log"
NO_BROWSER = "BOT_NO_BROWSER"  # tells main.py that the dashboard window is opened elsewhere (or already open)
START_TIMEOUT = 40  # seconds until the dashboard has to answer
STOP_TIMEOUT = 90    # seconds a bot that is just ending may take
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BROWSERS = (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe")


class StartError(Exception):
    """The bot did not start; the text is shown to the player."""


def is_running(url):
    try:
        with urllib.request.urlopen(url + "api/control", timeout=2) as answer:
            return answer.status == 200
    except OSError:
        return False


def wait_while_stopping(url, sleep):
    """Opened again right after 'Bot beenden': let the old bot finish first, it still holds the lock."""
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "api/state", timeout=2) as answer:
                if not json.load(answer).get("stopping"):
                    return
        except (OSError, ValueError):
            return
        sleep(0.5)


def find_browser():
    """Edge or Chrome: both can show a page as a window of its own. None if neither is installed."""
    folders = [os.environ.get(name) for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for browser in BROWSERS:
        for folder in filter(None, folders):
            if (Path(folder) / browser).exists():
                return str(Path(folder) / browser)
    return shutil.which("msedge") or shutil.which("chrome")


def show_open_window():
    """Brings the window to the front if it is already open."""
    if os.name != "nt":
        return False
    import ctypes
    user32 = ctypes.windll.user32
    window = user32.FindWindowW(None, APP_NAME)
    if window:
        user32.ShowWindow(window, 9)  # SW_RESTORE
        user32.SetForegroundWindow(window)
    return bool(window)


class PageApi:
    """What the page may call in its own window."""
    def __init__(self):
        self._window = None  # the underscore keeps pywebview from offering it to the page

    def close(self):
        self._window.destroy()


def own_window(url):
    """The dashboard in a window of the application; returns when it is closed. False if that is not possible."""
    try:
        import webview
        api = PageApi()
        api._window = webview.create_window(APP_NAME, url, width=1420, height=980, min_size=(380, 500),
                                            background_color="#0b1016", js_api=api)
        webview.start(gui="edgechromium")
        return True
    except Exception as error:  # package or WebView2 missing
        print(f"Own window not possible: {error}")
        return False


def open_window(url):
    if own_window(url):
        return
    browser = find_browser()
    if browser:
        subprocess.Popen([browser, f"--app={url}", "--window-size=1420,980"])
    else:
        webbrowser.open(url)


def log_file(n):
    return LOG_FILE if n == ACCOUNT else account_dir(n) / "runtime" / LOG_FILE.name


def start_bot(n=1):
    """Runs main.py for account n with a hidden console (chromedriver would otherwise open one), output goes to bot.log."""
    output = log_file(n)
    try:
        output.replace(output.with_suffix(".old.log"))
    except FileNotFoundError:
        pass
    except PermissionError:
        raise StartError(f"Account {n} wird gerade noch beendet. Bitte gleich noch einmal versuchen.")
    if INSTALLED:
        command = [sys.executable, "--bot"]
    else:
        python = Path(sys.executable).with_name("python.exe")
        command = [str(python if python.exists() else sys.executable), str(ROOT / "main.py")]
    with open(output, "w", encoding="utf-8") as log:
        return subprocess.Popen(
            command, cwd=account_dir(n),
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
            env={**os.environ, NO_BROWSER: "1", ACCOUNT_VARIABLE: str(n), "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
                 "PYINSTALLER_RESET_ENVIRONMENT": "1"})


def launch(sleep=time.sleep):
    """
    Starts the bots of all accounts if none is running yet and shows the window. StartError if the first of them
    does not come up; the others can be seen (and started) in the window.
    """
    if show_open_window():
        return
    config = load_config()["DEFAULT"]
    if not config.getboolean("dashboard", fallback=True):
        raise StartError("Das Dashboard ist in config/config.ini ausgeschaltet (dashboard = 0).")
    accounts.sweep()
    # asking a port nobody listens on takes two seconds, so the others are only asked if they seem to run
    present = [n for n in accounts.slots() if n == 1 or accounts.active(n)]
    for n in present:
        wait_while_stopping(accounts.url(n), sleep)
    running = next((n for n in present if is_running(accounts.url(n))), None)
    url = accounts.url(running or 1)
    if not running:
        first, *others = accounts.to_start()
        url, output = accounts.url(first), log_file(first)
        bot = start_bot(first)
        deadline = time.monotonic() + START_TIMEOUT
        while not is_running(url):
            if bot.poll() is not None or time.monotonic() > deadline:
                lines = output.read_text(encoding="utf-8", errors="replace").strip().splitlines()
                raise StartError("Der Bot ist nicht gestartet.\n\n" + "\n".join(lines[-4:]))
            sleep(0.5)
        for n in others:
            try:
                start_bot(n)
            except (OSError, StartError) as error:
                print(f"Account {n} not started: {error}")
    open_window(url)


def create_shortcut():
    """Puts a shortcut on the desktop; returns its path."""
    script = ("$shell = New-Object -ComObject WScript.Shell; "
              "$file = Join-Path $shell.SpecialFolders('Desktop') ($env:APP_NAME + '.lnk'); "
              "$link = $shell.CreateShortcut($file); $link.TargetPath = $env:APP_PYTHON; "
              "$link.Arguments = [char]34 + $env:APP_FILE + [char]34; $link.WorkingDirectory = $env:APP_ROOT; "
              "$link.IconLocation = $env:APP_ICON; $link.Save(); "
              "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Write-Output $file")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, encoding="utf-8",
        timeout=30, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
        env={**os.environ, "APP_NAME": APP_NAME, "APP_FILE": str(APP_FILE), "APP_ROOT": str(ROOT),
             "APP_ICON": str(ICON_FILE), "APP_PYTHON": str(Path(sys.executable).with_name("pythonw.exe"))})
    if result.returncode or result.stderr:
        raise StartError(f"Verknüpfung nicht angelegt: {result.stderr.strip()}")
    return result.stdout.strip()


def show_error(text):
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x10)
    else:
        print(text)


def run_bot():
    """The bot process of the installed application (started by start_bot)."""
    if sys.stdout is None:  # an .exe without console may get no output streams
        sys.stdout = sys.stderr = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    else:  # the .exe ignores PYTHONIOENCODING and PYTHONUNBUFFERED
        for stream in (sys.stdout, sys.stderr):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    import main as bot
    bot.run()


def check_connection():
    """Raises if the application cannot make secure connections; a game that does not answer is no fault of it."""
    from .direct_page import Session
    from .utils import BASE_URL, NeedsChrome
    try:
        Session().request("GET", BASE_URL + "/users/sign_in")
    except NeedsChrome as e:
        if "SSL" in str(e):
            raise


def self_test():
    """Used by installer/build.py: does the built application really start Chrome? The reason goes to the log."""
    import traceback
    try:
        import main as bot
        check_connection()
        bot.chrome_options.add_argument("--headless=new")
        browser = bot.new_browser()
        try:
            browser.get("data:text/html,<title>bereit</title>")
            return 0 if browser.title == "bereit" else 1
        finally:
            browser.quit()
    except Exception:
        LOG_FILE.write_text(traceback.format_exc(), encoding="utf-8")
        return 1


def main(arguments):
    if "--bot" in arguments:
        return run_bot()
    if "--selbsttest" in arguments:
        sys.exit(self_test())
    try:
        if "--verknuepfung" in arguments:
            print(create_shortcut())
        else:
            launch()
    except Exception as error:  # there is no console that could show it
        show_error(str(error) or type(error).__name__)
