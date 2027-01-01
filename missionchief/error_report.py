"""
The errors of the last days as text to copy, e.g. into an issue on GitHub: what happened, how often, with which
version, where in the code and what the bot did just before. Nothing private is in it: the login, mail addresses and the
name of the Windows user are replaced. Whether an error is still there comes from error_status.py.

Every error has a code like F-3a9c1e that is the same on all computers, so the same error is found again on GitHub.
"""
import hashlib
import platform
import re
import time
from functools import lru_cache
from urllib.parse import urlencode

from . import account, activity
from .error_status import FIXED, OPEN, UNSURE, add_status, group_key
from .releases import REPOSITORY
from .version import VERSION

ISSUES_URL = f"https://github.com/{REPOSITORY}/issues"
NEW_ISSUE_URL = f"{ISSUES_URL}/new"
MAX_URL = 7000  # GitHub refuses longer addresses, the complete text is on the clipboard
MAX_ERRORS = 50
HOURS = 7 * 24
ORDER = (OPEN, UNSURE, FIXED)
CUT_NOTE = "\n\n(gekürzt: Der vollständige Text ist kopiert, bitte hier mit Strg+V einfügen.)"
DETAILS = (("type_id", "Einsatztyp"), ("decision", "Letzte Entscheidung"), ("missing", "Das Spiel meldet"), ("patients", "Patienten"),
           ("name", "Name im Spiel"), ("action", "Aktion"), ("vehicle_type", "Fahrzeugtyp"))

_MAIL = re.compile(r"[\w.+-]+(?:@|%40)[\w-]+(?:\.[\w-]+)+")
_USER_FOLDER = re.compile(r"((?:[A-Za-z]:)?[\\/]+(?:Users|home)[\\/]+)[^\\/\r\n\"']+", re.IGNORECASE)
_FRAME = re.compile(r'^ +File "([^"]+)", line (\d+), in (\S+)', re.M)
_EXCEPTION = re.compile(r"^([A-Za-z_][\w.]*)(?::|$)", re.M)


@lru_cache(maxsize=1)
def _login(minute):
    """The player's mail address or name and the password, so that they never get into a report; read once a minute."""
    try:
        return [value for value in account.stored() or () if len(value) > 2]
    except Exception:
        return []


def without_private(text):
    """The text without the login, mail addresses and the name of the Windows user."""
    for value in _login(int(time.time() // 60)):
        text = re.sub(re.escape(value), "***", text, flags=re.IGNORECASE)
    return _USER_FOLDER.sub(r"\1***", _MAIL.sub("***@***", text))


def place(trace):
    """('AttributeError', 'mission.py', 'process', '261'): the last place in the bot itself. Empty strings without a trace."""
    frames = [(path.replace("\\", "/"), line, name) for path, line, name in _FRAME.findall(trace)]
    own = [f for f in frames if "/missionchief/" in "/" + f[0] and "site-packages" not in f[0] or f[0].endswith("main.py")]
    if not frames:
        return "", "", "", ""
    path, line, name = (own or frames)[-1]
    kinds = _EXCEPTION.findall(trace[[m.end() for m in _FRAME.finditer(trace)][-1]:])
    return kinds[0].rsplit(".", 1)[-1] if kinds else "", path.rsplit("/", 1)[-1], name, line


def code(error):
    """The same for the same error on every computer and, without a line number, in every version."""
    kind, file, function, _ = place(error["trace"])
    data = error["data"]
    if file:
        what = (kind, file, function)
    elif data.get("action"):
        what = (data["action"], error["msg"].rsplit(":" if "abgelehnt" in error["msg"] else " fehlgeschlagen", 1)[-1])
    else:
        what = (re.sub(r"\d+", "", data.get("name") or group_key(error["msg"])),)
    return "F-" + hashlib.sha1("|".join(what).encode("utf-8")).hexdigest()[:6]


def cause(error):
    """What kind of error it is, in words."""
    kind, file, function, line = place(error["trace"])
    if error["data"].get("connection"):
        return "Verbindung: Spiel, Internet oder Browser haben mehrmals nicht geantwortet"
    if file:
        return f"Fehler im Programm: {kind} in {file}, {function} (Zeile {line})"
    if error["data"].get("action"):
        return "Das Spiel hat eine Aktion nicht angenommen"
    if "noch nicht kennt" in error["msg"] or error["msg"].startswith("Neu im Spiel"):
        return "Neu im Spiel: Der Bot kennt es noch nicht"
    return "Unerwartetes Verhalten"


def collect(entries, hours=HOURS, now=None):
    """Errors of the last `hours` hours from the log entries (newest first); equal ones once, with their number n."""
    start = (now or time.time()) - hours * 3600
    found = {}
    for entry in entries:
        if entry.get("ts", 0) < start:
            break
        if entry.get("kind") != "error":
            continue
        message, data = without_private(entry.get("msg", "")), entry.get("data", {})
        key = group_key(message)
        if key in found:
            found[key]["n"] += data.get("count", 1)
            found[key]["first"] = entry["ts"]
        elif len(found) < MAX_ERRORS:
            found[key] = {"ts": entry["ts"], "first": entry["ts"], "kind": "error", "msg": message, "n": data.get("count", 1),
                          "data": data, "mission": data.get("mission"), "trace": without_private(data.get("trace", ""))}
    return list(found.values())


def _time(ts):
    return time.strftime("%d.%m.%Y %H:%M", time.localtime(ts))


def _block(text):
    return "```\n" + text.strip().replace("```", "'''") + "\n```"


def _describe(error, output):
    data = error["data"]
    times = f"{error['n']}×, zuerst {_time(error['first'])}, zuletzt {_time(error['ts'])}" if error["n"] > 1 else _time(error["ts"])
    lines = [f"### {code(error)}: {error['msg']}", f"- Art: {cause(error)}", f"- Aufgetreten: {times}"]
    if data.get("version") and data["version"] != VERSION:
        lines.append(f"- Mit Version: {data['version']}")
    if error["mission"]:
        lines.append(f"- Einsatz: {data.get('title') or ''} ({error['mission']})".replace(":  (", ": ("))
    lines += [f"- {label}: {without_private(' / '.join(str(data[key]).split(chr(10))))}" for key, label in DETAILS if data.get(key)]
    text = "\n".join(lines)
    if error["trace"]:
        text += "\n\n" + _block(error["trace"])
    if output and data.get("log"):
        text += "\n\nDavor im Protokoll:\n\n" + _block(without_private("\n".join(map(str, data["log"]))))
    return text


def environment(state=None):
    """Version, system and how the bot is set up; no names, credits or places."""
    state = activity.read_state() if state is None else state
    parts = [f"Leitstelle Autopilot {VERSION}", f"{platform.system()} {platform.release()}"]
    if state.get("chrome"):
        parts.append(f"Chrome {state['chrome']}")
    switches = [f"{label} {'an' if state[key] else 'aus'}" for key, label in (
        ("upgrade_bot", "Ausbau"), ("dry_run", "Probelauf"), ("share_alliance", "Teilen im Verband")) if key in state]
    if state.get("missions_total") is not None:
        switches.append(f"{state['missions_total']} eigene Einsätze offen")
    return ", ".join(parts) + ("\n" + ", ".join(switches) if switches else "")


def as_text(errors, output=True):
    """The whole report, ready for GitHub. output: with what the bot printed before."""
    return environment() + "\n\n" + "\n\n".join(_describe(e, output) for e in errors)


def issue_url(errors):
    """Address of GitHub's form for a new issue, already filled in; the player sends it off there."""
    title = f"{code(errors[0])}: {errors[0]['msg']}" if len(errors) == 1 else f"{len(errors)} Fehlermeldungen"

    def address(body):
        return f"{NEW_ISSUE_URL}?{urlencode({'title': title[:120], 'body': body})}"
    body = as_text(errors)
    if len(address(body)) > MAX_URL:
        body = as_text(errors, output=False)
    full = body
    while len(address(body)) > MAX_URL:
        full = full[:int(len(full) * 0.8)]
        body = full + ("\n```" if full.count("```") % 2 else "") + CUT_NOTE
    return address(body)


def view(entries, hours=HOURS, now=None):
    """What the dashboard shows: every error with its status and own text, and all that are not fixed together."""
    errors = sorted(add_status(collect(entries, hours, now), entries), key=lambda e: ORDER.index(e["status"]))
    shown = [{**{k: e.get(k) for k in ("ts", "kind", "msg", "n", "status", "fixed_in")}, "code": code(e), "cause": cause(e),
              "text": as_text([e]), "url": issue_url([e]), "known": f"{ISSUES_URL}?{urlencode({'q': code(e)})}"} for e in errors]
    left = [e for e in errors if e["status"] != FIXED]
    return {"errors": shown, "text": as_text(left) if left else "", "url": issue_url(left) if left else None}
