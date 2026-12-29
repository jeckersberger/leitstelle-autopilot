"""
Planned missions ('Beginn in: 01:45:20') need their vehicles only when they begin. Until shortly before that
nothing is sent, so the vehicles stay free for missions that are already running.
"""
import time

LEAD_SECONDS = 30 * 60  # alarm this long before the start: the way there and time to fetch what is missing


def start_time(entry, known=None, now=None):
    """
    When the mission of a list entry {planned, starts} begins, None for all others. If the page does not say it
    (e.g. already begun), a mission seen for the first time gets a minute until the next look.
    """
    if not entry.get("planned"):
        return None
    if entry.get("starts"):
        return entry["starts"]
    return known if known is not None else (now or time.time()) + LEAD_SECONDS + 60


def can_wait(mission, now=None):
    """True while it is too early to send anything."""
    return mission.starts_at is not None and mission.starts_at - (now or time.time()) > LEAD_SECONDS
