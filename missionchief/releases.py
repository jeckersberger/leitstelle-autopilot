"""
Updates of the installed application: looks for a newer release on GitHub, downloads its setup file and
checks it against the checksum GitHub publishes for it. (Run from the source code, updater.py uses git.)
"""
import hashlib
import json
import re
import subprocess
import urllib.error
import urllib.request

from .paths import APP_DATA_DIR
from .version import VERSION

REPOSITORY = "jeckersberger/leitstelle-autopilot"
LATEST_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPOSITORY}/releases/download/"
SETUP_NAME = re.compile(r"^Leitstelle-Autopilot-Setup-[\d.]+\.exe$")
MAX_SIZE = 300 * 1024 * 1024
DOWNLOAD_DIR = APP_DATA_DIR / "update"


class ReleaseError(Exception):
    """GitHub not reachable or the setup file is not what it should be."""


def _open(url, timeout):
    request = urllib.request.Request(url, headers={"User-Agent": "update-check"})
    return urllib.request.urlopen(request, timeout=timeout)


def as_numbers(version):
    """'2.10.0' -> (2, 10, 0), so that 2.10 is newer than 2.9."""
    return tuple(int(part) for part in version.split("."))


def latest():
    """{version, changes, url, sha256} of the newest release if it is newer than this bot, else None."""
    try:
        with _open(LATEST_URL, 20) as answer:
            release = json.load(answer)
    except urllib.error.HTTPError as error:
        if error.code == 404:  # nothing published yet
            return None
        raise ReleaseError(f"GitHub antwortet mit Fehler {error.code}")
    except (OSError, ValueError):
        raise ReleaseError("GitHub ist nicht erreichbar")
    version = str(release.get("tag_name", "")).removeprefix("v")
    if not re.fullmatch(r"\d+(\.\d+){1,3}", version) or as_numbers(version) <= as_numbers(VERSION):
        return None
    for asset in release.get("assets", []):
        digest = str(asset.get("digest") or "")
        url = str(asset.get("browser_download_url", ""))
        if SETUP_NAME.match(asset.get("name", "")) and url.startswith(DOWNLOAD_PREFIX) and digest.startswith("sha256:"):
            lines = [line.strip(" -*") for line in str(release.get("body") or "").splitlines()]
            return {"version": version, "changes": [line for line in lines if line], "url": url,
                    "sha256": digest.removeprefix("sha256:")}
    return None  # the setup file is still being built


def download(release):
    """Stores the setup file and returns its path; ReleaseError unless the checksum matches."""
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    for old in DOWNLOAD_DIR.glob("*.exe"):
        old.unlink(missing_ok=True)
    path = DOWNLOAD_DIR / f"Leitstelle-Autopilot-Setup-{release['version']}.exe"
    checksum, size = hashlib.sha256(), 0
    try:
        with _open(release["url"], 60) as answer, open(path, "wb") as file:
            while block := answer.read(1 << 20):
                size += len(block)
                if size > MAX_SIZE:
                    raise ReleaseError("Die Setup-Datei ist unerwartet groß")
                checksum.update(block)
                file.write(block)
        if checksum.hexdigest() != release["sha256"]:
            raise ReleaseError("Die heruntergeladene Datei ist beschädigt (Prüfsumme stimmt nicht)")
    except OSError:
        path.unlink(missing_ok=True)
        raise ReleaseError("Der Download ist abgebrochen")
    except ReleaseError:
        path.unlink(missing_ok=True)
        raise
    return path


def run_setup(path):
    """Installs silently over the running version; the setup starts the bot again afterwards."""
    subprocess.Popen([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/FORCECLOSEAPPLICATIONS"])
