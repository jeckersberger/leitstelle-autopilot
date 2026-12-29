"""Police cars for the prisoners of a mission: how many are needed, and sending them to the nearest free cell."""
import re

from . import activity
from .fleet import free_count
from .utils import wait_until

PRISONERS_TEXT = "Gefangene sollen abtransportiert werden"
WAITING_JS = "return (document.getElementById('h2_prisoners') || {}).textContent || '';"  # "32 Gefangene"
MAX_CARS = 20    # on their way to one mission at the same time
FREE_SHARE = 4   # at most every fourth free car, other missions need police as well
# first green cell button per vehicle; '/-1' = release the prisoners (never wanted)
PRISONER_LINKS_JS = """
var first = {};
document.querySelectorAll('a.btn-success').forEach(function (a) {
    var m = (a.getAttribute('href') || '').match(/^\\/vehicles\\/(\\d+)\\/gefangener\\/(\\d+)/);
    if (m && !first[m[1]]) { first[m[1]] = a.getAttribute('href'); }
});
return Object.keys(first).map(function (k) { return first[k]; });
"""
FETCH_OK_JS = """
var done = arguments[arguments.length - 1];
fetch(arguments[0], {credentials: 'same-origin'}).then(function (r) { done(r.ok); }).catch(function () { done(false); });
"""


def cars_needed(browser, ids, free):
    """
    Cars to have on the way for the prisoners waiting at the mission of the open page, one for each. At least 1:
    the number may be missing on the page. free: {vehicle type: free vehicles}.
    """
    waiting = re.search(r"\d+", str(browser.execute_script(WAITING_JS)))
    return max(1, min(int(waiting.group()) if waiting else 1, MAX_CARS, free_count(free, ids) // FREE_SHARE))


def transport(browser, title, mission_id):
    """
    'Gefangene sollen abtransportiert werden': the police cars at the scene get cell buttons
    (filled in by the page's JavaScript). Per car the first green button = nearest free cell.
    """
    if PRISONERS_TEXT not in (browser.page_source or ""):
        return 0
    wait_until(lambda: browser.execute_script(PRISONER_LINKS_JS), timeout=4)
    hrefs = browser.execute_script(PRISONER_LINKS_JS) or []
    sent = sum(1 for href in hrefs if browser.execute_async_script(FETCH_OK_JS, href))
    if sent:
        print(f"   prisoners: {sent} car(s) sent to a cell")
        activity.log("sprechwunsch", f"{title}: {sent}x Gefangene in Zelle", mission=mission_id)
    return sent
