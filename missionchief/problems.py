"""
Turns trouble the bot survives into errors of the dashboard, from where they can be reported on GitHub (error_report.py).
Without this it would only be a line in bot.log that nobody reads.

- caught: an exception somewhere in the bot. A mistake in the program counts at once, a bad connection only when it
  happens several times in a row. The same trouble is written again after a while, with the number of times.
- note: the game behaves in an unexpected way
- Stuck: a mission stays red and the bot sees no reason for it
"""
import sys
import threading
import time
import traceback

from . import activity
from .error_status import succeeded

REPEAT = 600  # seconds until the same trouble is written again
CONNECTION_IN_A_ROW = 3
STUCK_AFTER = 2 * 3600
MAX_TEXT = 300

_lock = threading.Lock()
_last, _hidden, _row, _success = {}, {}, {}, {}


def is_connection(error):
    """True if the network, the game or the browser did not answer; that is no mistake in the program."""
    text = str(error)
    return isinstance(error, OSError) or any(word in type(error).__name__ for word in ("Timeout", "Connection", "Protocol")) \
        or any(word in text for word in ("net::ERR", "status 0", "status 5", "Failed to fetch", "timed out"))


def _first_line(error):
    lines = str(error).strip().splitlines()
    return lines[0][:MAX_TEXT] if lines else ""


def _due(key, every):
    """How often it happened since it was last written, 0 if it is too early to write it again."""
    with _lock:
        _hidden[key] = _hidden.get(key, 0) + 1
        if time.time() - _last.get(key, 0) < every:
            return 0
        _last[key] = time.time()
        return _hidden.pop(key)


def caught(what, error, step=True, **data):
    """
    what: the part of the bot in German, e.g. 'Belohnungen abholen'. step: worked(what) is called when it goes well,
    so the dashboard can tell when it is fixed.
    """
    print(f"   {what} failed{' ' + str(data['title']) if data.get('title') else ''}: {type(error).__name__}: {_first_line(error)}")
    if is_connection(error):
        with _lock:
            _row[what] = _row.get(what, 0) + 1
            if _row[what] < CONNECTION_IN_A_ROW:
                return
        data["connection"] = True
    frames = traceback.extract_tb(error.__traceback__)
    count = _due((what, type(error).__name__, frames[-1].name if frames else ""), REPEAT)
    if count:
        trace = "".join(traceback.format_exception(type(error), error, error.__traceback__))
        activity.log("error", f"{what} fehlgeschlagen: {type(error).__name__}: {_first_line(error)}", count=count,
                     trace=trace[-activity.MAX_TRACE:], **({"step": what} if step else {}), **data)


def worked(what):
    """The part went well: ends a row of connection trouble and is remembered, see error_status.py."""
    with _lock:
        _row.pop(what, None)
        if time.time() - _success.get(what, 0) < REPEAT:
            return
        _success[what] = time.time()
    succeeded(what)


def note(message, every=86400, **data):
    """Something unexpected without an exception; the same message once per `every` seconds."""
    count = _due(message, every)
    if count:
        activity.log("error", message, count=count, **data)


class Stuck:
    """Notices own missions that stay red although the bot knows of nothing that is missing."""
    def __init__(self):
        self.since = {}  # mission id -> time it was first seen like that

    def check(self, missions, now=None):
        """missions: the own red ones without a known reason."""
        now = now or time.time()
        self.since = {m.id: self.since.get(m.id, now) for m in missions}
        for m in missions:
            if now - self.since[m.id] >= STUCK_AFTER:
                note(f"Einsatz seit über {STUCK_AFTER // 3600} Stunden rot, der Bot erkennt keinen Grund: {m.title or m.list_name.split(',')[0]}",
                     mission=m.id, type_id=m.type_id, decision=m.last_status,
                     missing=m.list_missing[:MAX_TEXT], patients=m.list_patients[:MAX_TEXT])


def install():
    """Also catches what ends a background thread or the whole program."""
    def thread_ended(args):
        if args.exc_value and not isinstance(args.exc_value, SystemExit):
            caught(f"Hintergrundaufgabe {args.thread.name if args.thread else ''}".strip(), args.exc_value, step=False)

    def program_ended(kind, error, trace):
        if not issubclass(kind, KeyboardInterrupt):
            caught("Programm", error, step=False)
        sys.__excepthook__(kind, error, trace)
    threading.excepthook, sys.excepthook = thread_ended, program_ended
