"""Page helpers and dispatch(): ticks the right vehicles on the open mission page and alarms them."""
import re
import threading
import time

from selenium.common import NoSuchElementException, TimeoutException, StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from . import no_crew, vehicle_choice

BASE_URL = "https://www.leitstellenspiel.de"

_ITEM_RE = re.compile(r"^\s*(\d+)\s*x?\s+(.+?)\s*$")

# Vehicles ticked by one browser are reserved for a while, so a parallel browser does not
# alarm the same vehicle for another mission (which would pull it away from the first one).
CLAIM_SECONDS = 90
_claims = {}  # vehicle id -> time claimed
_claims_lock = threading.Lock()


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


def _find_checkboxes(browser, type_ids):
    """The listed vehicles of these types, in the order of type_ids (preferred type first)."""
    boxes = []
    for vid in type_ids:
        boxes.extend(browser.find_elements(
            By.CSS_SELECTOR, f"input[type='checkbox'][vehicle_type_id='{vid}']"))
    return boxes


LOAD_MORE_SELECTOR = "a.missing_vehicles_load"  # 'Fahrzeuganzeige begrenzt! Mehr Fahrzeuge laden!'
MAX_LOAD_MORE = 4  # the button comes back until every page is loaded (2 pages with 1700 vehicles)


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


def _box_weight(box, weight):
    """What one ticked vehicle contributes: 1, or its capacity (litres, people) for capacity needs."""
    if weight is None:
        return 1
    try:
        type_id = int(box.get_attribute("vehicle_type_id"))
    except (TypeError, ValueError):
        return 0
    return weight(type_id, box.get_attribute("value"))


def _kilometres(text):
    try:
        return float((text or "").replace(",", ".") or "inf")
    except ValueError:
        return float("inf")


def _distance(box):
    return _kilometres(box.get_attribute("data-distance"))


def _candidates(browser, ids, weight):
    boxes = _find_checkboxes(browser, ids)
    # capacity needs: nearest first, vehicles that contribute nothing are useless
    return sorted((b for b in boxes if _box_weight(b, weight) > 0), key=_distance) if weight else boxes


def _best_first(browser, boxes, ids):
    """Interchangeable types by distance and suitability (vehicle_choice.py), otherwise in the order of `ids`."""
    extra = vehicle_choice.extra_km(ids)
    if not extra or len(boxes) < 2:
        return boxes
    # one request for all of them, a mission page lists hundreds
    found = browser.execute_script("return arguments[0].map(b => [b.getAttribute('vehicle_type_id'), b.getAttribute('data-distance')]);", boxes)
    if not isinstance(found, list) or len(found) != len(boxes):
        return boxes
    km = [_kilometres(distance) + extra.get(int(type_id), 0) for type_id, distance in found]
    return [box for _, _, box in sorted(zip(km, range(len(boxes)), boxes), key=lambda entry: entry[:2])]


LEAVE_OUT_JS = """var far = 0;
document.querySelectorAll('input.vehicle_checkbox').forEach(function (b) {
    if (parseFloat((b.getAttribute('data-distance') || '').replace(',', '.')) > arguments_max) { b.disabled = true; far++; }
});
return far;"""


def _leave_out_far(browser, max_km):
    """Makes vehicles further away than max_km unavailable; True if there are any (the list is sorted by distance)."""
    return max_km is not None and bool(browser.execute_script("var arguments_max = arguments[0]; " + LEAVE_OUT_JS, max_km))


def _enough_listed(browser, wanted):
    """
    True if every requested label can be covered by the vehicles already listed. Disabled ones (e.g. a
    trailer without a free towing vehicle) and those just taken by another browser do not count.
    """
    for ids, amount, weight in wanted.values():
        found = 0
        for box in _candidates(browser, ids, weight):
            if found >= amount:
                break
            if (not box.is_selected() and box.is_enabled() and not is_claimed(box.get_attribute("value"))
                    and not no_crew.is_blocked(box.get_attribute("value"))):
                found += _box_weight(box, weight)
        if found < amount:
            return False
    return True


def _show_all_groups(browser, type_ids=()):
    """Clicks the 'Alles' vehicle group tab so every vehicle checkbox is visible."""
    try:
        button = browser.find_element(
            By.XPATH, "//a[contains(@class, 'vehicle_group') and normalize-space(text())='Alles']")
        browser.execute_script("arguments[0].click();", button)
        wait_until(lambda: _find_checkboxes(browser, type_ids), timeout=1)
        return True
    except NoSuchElementException:
        return False


def _credit_other_capacities(box, label, wanted, sent):
    """A fire engine ticked for one need also brings its water and crew: count them for the other needs."""
    try:
        type_id = int(box.get_attribute("vehicle_type_id"))
    except (TypeError, ValueError):
        return
    for other, (ids, _, weight) in wanted.items():
        if other != label and weight is not None and type_id in ids:
            sent[other] += _box_weight(box, weight)


def dispatch(browser, wanted, max_km=None):
    """
    Selects vehicles on the mission page that is currently open and alerts them
    with a single click.

    :param wanted: dict  label -> (list of vehicle_type_ids, amount) or, for capacity needs,
                   (type_ids, amount, weight) with weight(type_id, vehicle_id) = contribution
    :param max_km: vehicles further away stay at home, None = no limit
    :return: dict label -> number of vehicles selected (capacity needs: amount covered)
    """
    sent = {label: 0 for label in wanted}
    wanted = {label: (spec[0], spec[1], spec[2] if len(spec) > 2 else None)
              for label, spec in wanted.items() if spec[0] and spec[1] > 0}
    if not wanted:
        return sent

    all_ids = [vid for ids, _, _ in wanted.values() for vid in ids]
    if not _find_checkboxes(browser, all_ids):
        _show_all_groups(browser, all_ids)
    for _ in range(MAX_LOAD_MORE):  # only load the long list when it is needed
        far = _leave_out_far(browser, max_km)
        if far or _enough_listed(browser, wanted) or not _load_missing_vehicles(browser):
            break
    else:
        _leave_out_far(browser, max_km)

    used = set()  # vehicle ids already ticked, so overlapping type groups don't double-count
    wait = WebDriverWait(browser, 5)
    for label, (ids, amount, weight) in wanted.items():
        if sent[label] >= amount:
            continue
        boxes = _candidates(browser, ids, weight)
        for box in boxes if weight else _best_first(browser, boxes, ids):
            if sent[label] >= amount:
                break
            try:
                key = box.get_attribute("value") or box.get_attribute("id")
                if key in used or no_crew.is_blocked(key) or box.is_selected() or not box.is_enabled():
                    continue
                wait.until(EC.element_to_be_clickable(box))
            except (TimeoutException, StaleElementReferenceException):
                continue
            if not claim_vehicle(key):  # another browser just took it
                continue
            try:
                browser.execute_script("arguments[0].click();", box)
            except StaleElementReferenceException:
                release_vehicles([key])
                continue
            used.add(key)
            sent[label] += _box_weight(box, weight)
            _credit_other_capacities(box, label, wanted, sent)
        if sent[label] < amount:
            print(f"   only {sent[label]}/{amount} available for {label} (types {ids})")

    if sum(sent.values()) > 0:
        try:
            alarm = browser.find_element(By.ID, "mission_alarm_btn")
            browser.execute_script("arguments[0].click();", alarm)
            wait_until(lambda: _is_gone(alarm), timeout=3)  # form submitted -> page reloads
            no_crew.alarmed(used)
        except NoSuchElementException:
            print("   alert button not found - nothing was sent")
            release_vehicles(used)
            return {label: 0 for label in sent}
    return sent


def send_single_vehicle(browser, mission_id, vehicle_id, amount):
    """Opens the mission page and alerts `amount` vehicles of the given types."""
    browser.get(f"{BASE_URL}/missions/{mission_id}")
    wait_for_page(browser)
    return dispatch(browser, {"vehicle": (vehicle_id, amount)})["vehicle"]
