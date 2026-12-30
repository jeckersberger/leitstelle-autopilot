"""
Today's figures from the game's own finance page: the profit for the dashboard and what may still be spent.
"""
import re
import time

DAY_PAGE = "/credits/overview"  # one row per day: sum, expenses, income, date
KEEP_PROFIT = 10  # percent of each day's income that is never spent (slider in the dashboard)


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


def left_to_spend(day, keep=KEEP_PROFIT):
    """Credits the bot may spend today; what the player spends counts as well. 0 if the figures are not known."""
    return max(0, day["earned"] * (100 - keep) // 100 - day["spent"]) if day else 0
