"""
The errors of the last days as text to copy, e.g. into an issue on GitHub: what happened, how often, with which
version and - if the program itself failed - where in the code. Nothing private is in it: mail addresses and the
name of the Windows user are replaced. Whether an error is still there comes from error_status.py.
"""
import platform
import re
import time
from urllib.parse import urlencode

from .error_status import FIXED, OPEN, UNSURE, add_status, group_key
from .releases import REPOSITORY
from .version import VERSION

NEW_ISSUE_URL = f"https://github.com/{REPOSITORY}/issues/new"
MAX_URL = 7000  # GitHub refuses longer addresses, the complete text is on the clipboard
MAX_ERRORS = 50
HOURS = 7 * 24
ORDER = (OPEN, UNSURE, FIXED)
CUT_NOTE = "\n\n(gekürzt: Der vollständige Text ist kopiert, bitte hier mit Strg+V einfügen.)"

_MAIL = re.compile(r"[\w.+-]+(?:@|%40)[\w-]+(?:\.[\w-]+)+")
_USER_FOLDER = re.compile(r"((?:[A-Za-z]:)?[\\/]+(?:Users|home)[\\/]+)[^\\/\r\n\"']+", re.IGNORECASE)


def without_private(text):
    """The text without mail addresses and without the name of the Windows user."""
    return _USER_FOLDER.sub(r"\1***", _MAIL.sub("***@***", text))


def collect(entries, hours=HOURS, now=None):
    """Errors of the last `hours` hours from the log entries (newest first); equal ones once, with their number n."""
    start = (now or time.time()) - hours * 3600
    found = {}
    for entry in entries:
        if entry.get("ts", 0) < start:
            break
        if entry.get("kind") != "error":
            continue
        message = without_private(entry.get("msg", ""))
        key = group_key(message)
        if key in found:
            found[key]["n"] += 1
        elif len(found) < MAX_ERRORS:
            data = entry.get("data", {})
            found[key] = {"ts": entry["ts"], "kind": "error", "msg": message, "n": 1, "data": data,
                          "mission": data.get("mission"), "trace": without_private(data.get("trace", ""))}
    return list(found.values())


def _describe(error):
    when = time.strftime("%d.%m.%Y %H:%M", time.localtime(error["ts"]))
    text = f"- {when}{f' ({error['n']}×)' if error['n'] > 1 else ''}: {error['msg']}"
    version = error["data"].get("version")
    if version and version != VERSION:
        text += f" [Version {version}]"
    if error["mission"]:
        text += f" [Einsatz {error['mission']}]"
    if error["trace"]:
        text += f"\n\n```\n{error['trace'].strip()}\n```\n"
    return text


def as_text(errors):
    """The whole report, ready for GitHub."""
    return f"Leitstelle Autopilot {VERSION}, {platform.system()} {platform.release()}\n\n" + "\n".join(map(_describe, errors))


def issue_url(errors):
    """Address of GitHub's form for a new issue, already filled in; the player sends it off there."""
    title = errors[0]["msg"] if len(errors) == 1 else f"{len(errors)} Fehlermeldungen"
    body = as_text(errors)
    fields = {"title": title[:120], "body": body}
    while len(f"{NEW_ISSUE_URL}?{urlencode(fields)}") > MAX_URL:
        body = body[:int(len(body) * 0.8)]
        fields["body"] = body + CUT_NOTE
    return f"{NEW_ISSUE_URL}?{urlencode(fields)}"


def view(entries, hours=HOURS, now=None):
    """What the dashboard shows: every error with its status and own text, and all that are not fixed together."""
    errors = sorted(add_status(collect(entries, hours, now), entries), key=lambda e: ORDER.index(e["status"]))
    shown = [{**{k: e.get(k) for k in ("ts", "kind", "msg", "n", "status", "fixed_in")},
              "text": as_text([e]), "url": issue_url([e])} for e in errors]
    left = [e for e in errors if e["status"] != FIXED]
    return {"errors": shown, "text": as_text(left) if left else "", "url": issue_url(left) if left else None}
