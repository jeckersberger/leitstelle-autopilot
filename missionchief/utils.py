"""Page helpers and dispatch(): ticks the right vehicles on the open mission page and alarms them."""
import re
import threading
import time
from typing import NamedTuple

from selenium.common import NoSuchElementException, TimeoutException, StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from . import no_crew, vehicle_choice

BASE_URL = "https://www.leitstellenspiel.de"

_ITEM_RE = re.compile(r"^\s*(\d+)\s*x?\s+(.+?)\s*$")

# Vehicles ticked by one browser are reserved for a while, so a parallel browser does not
# alarm the same vehicle for another mission (which would pull it away from the first one).
CLAIM_SECONDS = 90
_claims = {}  # vehicle id -> time claimed
_claims_lock = threading.Lock()


class NeedsChrome(Exception):
    """A mission page cannot be handled without the browser (see direct_page.py). Nothing was alarmed."""


def claim_vehicle(vehicle_id, now=None):
    """True if the vehicle was free to claim (and is now claimed)."""
    now = now or time.time()
    with _claims_lock:
        if now - _claims.get(vehicle_id, 0) < CLAIM_SECONDS:
            return False
        _claims[vehicle_id] = now
        if len(_claims) > 5000:
            for vid in [v for v, t in _claims.items() if now - t >= CLAIM_SECONDS]:
                del _claims[vid]
        return True


def is_claimed(vehicle_id, now=None):
    with _claims_lock:
        return (now or time.time()) - _claims.get(vehicle_id, 0) < CLAIM_SECONDS


def release_vehicles(vehicle_ids):
    with _claims_lock:
        for vid in vehicle_ids:
            _claims.pop(vid, None)


def wait_until(condition, timeout=3.0, poll=0.1):
    """Polls condition() until it is truthy or the timeout passes; returns the last result."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            result = condition()
        except Exception:
            result = False
        if result or time.monotonic() >= deadline:
            return result
        time.sleep(poll)


def _is_gone(element):
    """True once the element is no longer attached (page was reloaded/submitted)."""
    try:
        element.is_enabled()
        return False
    except StaleElementReferenceException:
        return True
    except Exception:
        return True


def wait_for_page(browser, timeout=10):
    """Wait until the current document has finished loading."""
    try:
        WebDriverWait(browser, timeout).until(
            lambda d: d.execute_script("return document.readyState") == "complete")
    except TimeoutException:
        print("Page did not finish loading in time")


def parse_vehicle_list(text):
    """
    Parses texts like 'Fehlende Fahrzeuge: 2 Löschfahrzeuge, 1 ELW 1'
    into {'Löschfahrzeuge': 2, 'ELW 1': 1}. Lines may contain several lists.
    Items without a leading amount are ignored.
    """
    result = {}
    if not text:
        return result
    for line in text.splitlines():
        payload = line.split(":", 1)[-1]
        for item in payload.split(","):
            match = _ITEM_RE.match(item)
            if not match:
                continue
            amount, name = int(match.group(1)), match.group(2)
            result[name] = result.get(name, 0) + amount
    return result


LOAD_MORE_SELECTOR = "a.missing_vehicles_load"  # 'Fahrzeuganzeige begrenzt! Mehr Fahrzeuge laden!'
MAX_TICK_ROUNDS = 3  # a vehicle another tick has locked is replaced by the next one
MAX_LOAD_MORE = 4  # the button comes back until every page is loaded (2 pages with 1700 vehicles)


# mountain rescue and helicopters: few stations have them, and helicopters are fast
FAR_TYPES = {149, 150, 151, 152, 153, 154, 155, 158, 31, 157, 61, 156, 96}
FAR_FACTOR = 2  # they may come from this many times as far

# One call for the whole list: asking for every box on its own took seconds with hundreds of vehicles.
READ_BOXES_JS = """return Array.from(document.querySelectorAll("input[type='checkbox'][vehicle_type_id]")).map(function (b) {
    return [b.value, b.getAttribute('vehicle_type_id'), b.getAttribute('data-distance'),
            !b.disabled && !b.checked && b.offsetParent !== null];
});"""
# Ticks the vehicles one after the other and returns those that worked: a tick may lock others (a trailer takes its
# towing vehicle along).
TICK_JS = """var boxes = {}, ticked = [];
document.querySelectorAll("input[type='checkbox'][vehicle_type_id]").forEach(function (b) { boxes[b.value] = b; });
arguments[0].forEach(function (id) {
    var b = boxes[id];
    if (b && !b.disabled && !b.checked) { b.click(); if (b.checked) { ticked.push(id); } }
});
return ticked;"""


class Box(NamedTuple):
    """One vehicle in the list of a mission page."""
    id: str
    type_id: int
    km: float
    usable: bool


def _kilometres(text):
    try:
        return float((text or "").replace(",", ".") or "inf")
    except ValueError:
        return float("inf")


def _read_boxes(browser):
    return [Box(str(value), int(type_id), _kilometres(km), usable)
            for value, type_id, km, usable in browser.execute_script(READ_BOXES_JS) or []]


def _too_far(box, max_km):
    return max_km is not None and max_km * (FAR_FACTOR if box.type_id in FAR_TYPES else 1) < box.km < float("inf")


def _weight(box, weight):
    """What one vehicle contributes: 1, or its capacity (litres, people) for capacity needs."""
    return weight(box.type_id, box.id) if weight else 1


def _ranked(boxes, ids, weight):
    """The boxes that fit a need, best one first."""
    order = {type_id: n for n, type_id in reversed(list(enumerate(ids)))}
    fitting = [b for b in boxes if b.type_id in order]
    if weight:  # capacity: nearest first, vehicles that contribute nothing are useless
        return sorted((b for b in fitting if _weight(b, weight) > 0), key=lambda b: b.km)
    fitting.sort(key=lambda b: order[b.type_id])
    extra = vehicle_choice.extra_km(ids)  # interchangeable types go by distance and suitability
    return sorted(fitting, key=lambda b: b.km + extra.get(b.type_id, 0)) if extra else fitting


def _count(sent, wanted, label, box):
    """Adds a vehicle to its need; a fire engine also brings its water and crew for the other needs."""
    sent[label] += _weight(box, wanted[label][2])
    for other, (ids, _, weight) in wanted.items():
        if other != label and weight and box.type_id in ids:
            sent[other] += _weight(box, weight)


def _choose(boxes, wanted, sent, max_km=None, claim=True):
    """
    [(label, box)] that cover what `sent` leaves open of `wanted`. With `claim` they are reserved, so no other browser
    takes them.
    """
    sent, chosen, used = dict(sent), [], set()
    for label, (ids, amount, weight) in wanted.items():
        for box in _ranked(boxes, ids, weight):
            if sent[label] >= amount:
                break
            if not box.usable or box.id in used or _too_far(box, max_km) or no_crew.is_blocked(box.id):
                continue
            if not claim_vehicle(box.id) if claim else is_claimed(box.id):
                continue
            used.add(box.id)
            chosen.append((label, box))
            _count(sent, wanted, label, box)
    return chosen


def _all_listed(boxes, wanted, max_km):
    """True if loading more vehicles would not help: every need is covered or its next vehicles are too far away."""
    for label, need in wanted.items():
        ids, amount, weight = need
        found = _choose(boxes, {label: need}, {label: 0}, max_km, claim=False)
        if sum(_weight(box, weight) for _, box in found) < amount and not any(b.type_id in ids and _too_far(b, max_km) for b in boxes):
            return False
    return True


def _load_missing_vehicles(browser):
    """The mission page lists only the nearest vehicles; this loads the next page. False if there is none."""
    links = [l for l in browser.find_elements(By.CSS_SELECTOR, LOAD_MORE_SELECTOR) if l.is_displayed()]
    if not links:
        return False
    before = len(browser.find_elements(By.CSS_SELECTOR, "input.vehicle_checkbox"))
    browser.execute_script("arguments[0].click();", links[0])
    # done as soon as more vehicles are listed (or the button is gone)
    wait_until(lambda: len(browser.find_elements(By.CSS_SELECTOR, "input.vehicle_checkbox")) > before
               or not any(l.is_displayed() for l in browser.find_elements(By.CSS_SELECTOR, LOAD_MORE_SELECTOR)),
               timeout=8)
    return True


def _show_all_groups(browser):
    """Clicks the 'Alles' vehicle group tab so every vehicle checkbox is visible."""
    try:
        button = browser.find_element(
            By.XPATH, "//a[contains(@class, 'vehicle_group') and normalize-space(text())='Alles']")
        browser.execute_script("arguments[0].click();", button)
        wait_until(lambda: _read_boxes(browser), timeout=1)
        return True
    except NoSuchElementException:
        return False


def dispatch(browser, wanted, max_km=None):
    """
    Selects vehicles on the mission page that is currently open and alerts them
    with a single click.

    :param wanted: dict  label -> (list of vehicle_type_ids, amount) or, for capacity needs,
                   (type_ids, amount, weight) with weight(type_id, vehicle_id) = contribution
    :param max_km: vehicles further away stay at home (FAR_TYPES: FAR_FACTOR times as far), None = no limit
    :return: dict label -> number of vehicles selected (capacity needs: amount covered)
    """
    sent = {label: 0 for label in wanted}
    wanted = {label: (spec[0], spec[1], spec[2] if len(spec) > 2 else None)
              for label, spec in wanted.items() if spec[0] and spec[1] > 0}
    if not wanted:
        return sent

    boxes = _read_boxes(browser)
    if not {b.type_id for b in boxes} & {i for ids, _, _ in wanted.values() for i in ids} and _show_all_groups(browser):
        boxes = _read_boxes(browser)
    for _ in range(MAX_LOAD_MORE):  # only load the long list when it is needed
        if _all_listed(boxes, wanted, max_km) or not _load_missing_vehicles(browser):
            break
        boxes = _read_boxes(browser)

    used = set()  # ids of the ticked vehicles
    for _ in range(MAX_TICK_ROUNDS):
        chosen = _choose(boxes, wanted, sent, max_km)
        ticked = set(browser.execute_script(TICK_JS, [box.id for _, box in chosen]) or ()) if chosen else set()
        for label, box in chosen:
            if box.id in ticked:
                _count(sent, wanted, label, box)
        used |= ticked
        failed = [box.id for _, box in chosen if box.id not in ticked]
        release_vehicles(failed)
        if not failed:
            break
        boxes = _read_boxes(browser)
    for label, (ids, amount, _) in wanted.items():
        if sent[label] < amount:
            print(f"   only {sent[label]}/{amount} available for {label} (types {ids})")

    if used:
        try:
            alarm = browser.find_element(By.ID, "mission_alarm_btn")
            browser.execute_script("arguments[0].click();", alarm)
            wait_until(lambda: _is_gone(alarm), timeout=3)  # form submitted -> page reloads
            no_crew.alarmed(used)
        except NeedsChrome:
            release_vehicles(used)
            raise
        except NoSuchElementException:
            print("   alert button not found - nothing was sent")
            release_vehicles(used)
            return {label: 0 for label in sent}
    return sent
