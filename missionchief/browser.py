"""
The Chrome windows of the bot, as light as possible: nobody looks at them, so pictures, map tiles and everything from
other servers stay out, and Windows gives other programs (games ...) the processor first.
"""
import subprocess
from urllib.parse import urlparse

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service

# no window: the installed application has no console, chromedriver would open one. Chrome inherits the low priority.
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
LIGHT = (
    "--window-size=1920,1080", "--disable-gpu", "--disable-extensions", "--disable-background-networking", "--mute-audio",
    "--blink-settings=imagesEnabled=false", "--renderer-process-limit=1", "--disable-site-isolation-trials",
    "--disable-features=IsolateOrigins,site-per-process,Translate,OptimizationHints,MediaRouter",
)


def options_for(headless, base_url):
    """Chrome options; a visible window (headless off) shows the game as usual."""
    options = Options()
    if headless:
        host = urlparse(base_url).hostname.removeprefix("www.")
        options.add_argument("--headless=new")
        for argument in LIGHT:
            options.add_argument(argument)
        options.add_argument(f"--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE *.{host} , EXCLUDE {host} , "
                             "EXCLUDE 127.0.0.1 , EXCLUDE localhost")
    return options


def start(options):
    service = Service()
    service.creation_flags = FLAGS
    return webdriver.Chrome(options=options, service=service)
