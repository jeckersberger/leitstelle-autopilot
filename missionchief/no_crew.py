"""
Vehicles that never leave: the game lists a vehicle without a (trained) crew as free and accepts the
alarm, but it stays at the station. Whoever is still in status 2 minutes after the alarm, twice in a row,
is not alarmed and not counted for a while.
"""
import threading
import time

from . import activity

AT_STATION = 2          # FMS 2 = frei auf Wache
MOVED_AFTER = 180       # seconds; /api/vehicles lags behind by a minute or more
STRIKES = 2
BLOCK_SECONDS = 3600    # then it gets one more try, the crew may be trained by now

_lock = threading.Lock()  # the browsers alarm in parallel
_sent = {}     # vehicle id (str) -> time alarmed, until it is seen on the move
_strikes = {}  # vehicle id -> alarms in a row without moving
_blocked = {}  # vehicle id -> blocked until


def reset():
    with _lock:
        for memory in (_sent, _strikes, _blocked):
            memory.clear()


def alarmed(vehicle_ids, now=None):
    with _lock:
        for vid in vehicle_ids:
            _sent.setdefault(str(vid), now or time.time())  # alarmed again: the first alarm counts


def is_blocked(vehicle_id, now=None):
    with _lock:
        return _blocked.get(str(vehicle_id), 0) > (now or time.time())


def update(vehicles, now=None):
    """Compares the alarmed vehicles with /api/vehicles."""
    now = now or time.time()
    stuck = []
    with _lock:
        for v in vehicles:
            vid = str(v["id"])
            if vid not in _sent:
                continue
            if v.get("fms_real") != AT_STATION:
                del _sent[vid]
                _strikes.pop(vid, None)
            elif now - _sent[vid] >= MOVED_AFTER:
                del _sent[vid]
                _strikes[vid] = _strikes.get(vid, 0) + 1
                if _strikes[vid] >= STRIKES:
                    _blocked[vid] = now + BLOCK_SECONDS
                    stuck.append(v)
    for v in stuck:
        activity.log("info", f"{v.get('caption', 'Fahrzeug')} rückt nicht aus (keine Besatzung?) - "
                             f"wird {BLOCK_SECONDS // 60} Minuten nicht alarmiert", vehicle=v["id"])


def usable(vehicles, now=None):
    return [v for v in vehicles if not is_blocked(v["id"], now)]
