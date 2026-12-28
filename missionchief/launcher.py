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

from .account import load_config
from .paths import APP_NAME, INSTALLED, ROOT, RUNTIME_DIR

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


def start_bot():
    """Runs main.py with a hidden console (chromedriver would otherwise open one), output goes to bot.log."""
    if LOG_FILE.exists():
        os.replace(LOG_FILE, LOG_FILE.with_suffix(".old.log"))
    if INSTALLED:
        command = [sys.executable, "--bot"]
    else:
        python = Path(sys.executable).with_name("python.exe")
        command = [str(python if python.exists() else sys.executable), str(ROOT / "main.py")]
    with open(LOG_FILE, "w", encoding="utf-8") as log:
        return subprocess.Popen(
            command, cwd=RUNTIME_DIR.parent,
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
            env={**os.environ, NO_BROWSER: "1", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
                 "PYINSTALLER_RESET_ENVIRONMENT": "1"})


def launch(sleep=time.sleep):
    """Starts the bot if it is not running yet and shows its window. StartError if it does not come up."""
    if show_open_window():
        return
    config = load_config()["DEFAULT"]
    if not config.getboolean("dashboard", fallback=True):
        raise StartError("Das Dashboard ist in config/config.ini ausgeschaltet (dashboard = 0).")
    url = f"http://127.0.0.1:{config.getint('dashboard_port', fallback=8765)}/"
    wait_while_stopping(url, sleep)
    if not is_running(url):
        bot = start_bot()
        deadline = time.monotonic() + START_TIMEOUT
        while not is_running(url):
            if bot.poll() is not None or time.monotonic() > deadline:
                lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").strip().splitlines()
                raise StartError("Der Bot ist nicht gestartet.\n\n" + "\n".join(lines[-4:]))
            sleep(0.5)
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


def self_test():
    """Used by installer/build.py: does the built application really start Chrome? The reason goes to the log."""
    import traceback
    try:
        import main as bot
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
