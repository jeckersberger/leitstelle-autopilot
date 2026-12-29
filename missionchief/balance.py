"""
Profit for the dashboard: today's figures from the game's own finance page, and the last 24 hours from the balance.

Profit = balance now - balance then, so it contains everything: missions, bonuses, purchases of the bot and
purchases the player made. What was earned = profit + what the bot spent in that time.
"""
import json
import os
import re
import time

from .paths import BALANCE_FILE

INTERVAL = 10 * 60  # seconds between two samples
KEEP = 4 * 86400
DAY_PAGE = "/credits/overview"  # one row per day: sum, expenses, income, date
LATE = 2 * 3600     # a sample this much older than the window still stands for its start


def today(page, now=None):
    """
    {date, profit, earned, spent} of today from the game's finance page, exactly as the game shows it.
    Zeros while nothing was booked today, None if the page is not the expected one.
    """
    date, days = time.strftime("%d.%m.%Y", time.localtime(now)), {}
    for row in re.findall(r"(?s)<tr[^>]*>(.*?)</tr>", page or ""):
        cells = [re.sub(r"<[^>]+>|\s", "", c) for c in re.findall(r"(?s)<td[^>]*>(.*?)</td>", row)]
        if len(cells) == 4 and all(re.fullmatch(r"-?[\d.]+", c) for c in cells[:3]):
            days[cells[3]] = [int(c.replace(".", "")) for c in cells[:3]]
    if not days:
        return None
    total, spent, earned = days.get(date, (0, 0, 0))
    return {"date": date, "profit": total, "earned": earned, "spent": abs(spent)}


def read(path=None):
    """[[time, credits]], oldest first."""
    try:
        with open(path or BALANCE_FILE, encoding="utf-8") as file:
            samples = json.load(file)
        return [[float(ts), int(credits)] for ts, credits in samples]
    except (OSError, ValueError, TypeError):
        return []


def record(credits, now=None, path=None):
    """Adds the balance as a sample unless the last one is younger than INTERVAL."""
    path, now = path or BALANCE_FILE, now or time.time()
    samples = read(path)
    if samples and 0 <= now - samples[-1][0] < INTERVAL:
        return
    samples = [s for s in samples if now - KEEP < s[0] <= now] + [[now, credits]]
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as file:
        json.dump(samples, file)
    os.replace(tmp, path)


def profit(samples, entries, hours=24, now=None, current=None):
    """
    {profit, earned, spent, hours} since the start of the window, None without two samples in it.
    `hours` is shorter than asked for while the bot has not measured that long. entries: activity log,
    current: the balance right now, newer than the last sample.
    """
    now = now or time.time()
    start = now - hours * 3600
    before = [s for s in samples if start - LATE <= s[0] <= start]
    inside = [s for s in samples if start < s[0] <= now]
    window = before[-1:] + inside + ([[now, current]] if current is not None else [])
    if len(window) < 2:
        return None
    (first, then), (last, latest) = window[0], window[-1]
    spent = sum(e.get("data", {}).get("cost") or 0 for e in entries
                if first < e.get("ts", 0) <= last and e.get("kind") != "plan")
    return {"profit": latest - then, "earned": latest - then + spent, "spent": spent,
            "hours": hours if before else min(hours, (now - first) / 3600)}
