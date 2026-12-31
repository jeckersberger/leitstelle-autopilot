"""
Mission pages without a browser: DirectPage loads one over HTTP and answers the questions the mission logic asks
Chrome (the same find_elements / execute_script calls). That costs hardly any memory, and many can be open at once.

Only what the logic needs is known here. Everything else raises NeedsChrome, and the mission is done again in the main
browser (workers.py). That includes pages where the game's own script fills in something: cells for prisoners, event items.
"""
import html
import json
import re
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin

import urllib3
from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException
from selenium.webdriver.common.by import By

from .alerts import PATIENT_ALERT_XPATH
from .alliance_missions import TYPES_JS
from .mission_info import HELP_TABLES
from .prisoners import PRISONERS_TEXT
from .utils import BASE_URL, LOAD_MORE_SELECTOR, READ_BOXES_JS, TICK_JS, NeedsChrome

TIMEOUT = urllib3.Timeout(connect=10, read=25)
CLICK_JS = "arguments[0].click();"
AT_STATION = "2"
EVENT_ITEM = "easter-egg-link"
TITLE, PATIENTS = "missionH1", "patient_full_view"  # the game shows the title in capitals

_CHECKBOX = re.compile(r"<input\b[^>]*\bvehicle_type_id=[^>]*>", re.S)
_ATTRIBUTE = re.compile(r"""([\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_FORM = re.compile(r"""<form\b[^>]*\bid="mission-form".*?</form>""", re.S)
_INPUT = re.compile(r"<input\b[^>]*>", re.S)
_VEHICLE_TABLE = re.compile(r"""(<tbody id="vehicle_show_table_body_all">).*?(</tbody>)""", re.S)
_SCRIPTS = re.compile(r"<(script|style)\b.*?</\1>", re.S | re.I)
_SPACE = re.compile(r"[ \t\r\n\f]+")  # not the fixed space, Chrome keeps it as well
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_BLOCKS = {"br", "div", "p", "li", "ul", "ol", "table", "tr", "h1", "h2", "h3", "h4", "h5", "form"}


class Session:
    """HTTP connections with the login of a browser; may be used by several threads."""
    def __init__(self, connections=8):
        self.http = urllib3.PoolManager(maxsize=connections, block=True, timeout=TIMEOUT, retries=False)
        self.headers = {}

    def take_over(self, browser):
        """Copies the login; done again before every round, the game may renew it."""
        self.headers = {"User-Agent": browser.execute_script("return navigator.userAgent"),
                        "Accept-Language": "de-DE,de;q=0.9", "Accept-Encoding": "gzip",
                        "Cookie": "; ".join(f"{c['name']}={c['value']}" for c in browser.get_cookies())}

    def request(self, method, url, fields=None):
        """The answer; a redirect is not followed. NeedsChrome if the game did not answer or wants a login."""
        if not url.startswith(BASE_URL + "/"):  # the login belongs to the game only
            raise NeedsChrome(f"other server: {url}")
        headers, body = dict(self.headers), None
        if fields is not None:
            headers.update({"Content-Type": "application/x-www-form-urlencoded", "Origin": BASE_URL})
            body = urlencode(fields)
        try:
            answer = self.http.request(method, url, headers=headers, body=body, redirect=False)
        except urllib3.exceptions.HTTPError as e:
            raise NeedsChrome(type(e).__name__)
        if answer.status >= 400 or "/users/sign_in" in (answer.headers.get("Location") or ""):
            raise NeedsChrome(f"status {answer.status}")
        return answer


class Element:
    """A part of the page with the few abilities of a selenium element that are used."""
    def __init__(self, tag="", attributes=(), parent=None, on_click=None):
        self.tag, self.attributes, self.parent, self.on_click = tag, dict(attributes), parent, on_click
        self.children = []  # elements and texts
        self.gone = False

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Element):
                yield from child.walk()

    def has_class(self, name):
        return name in (self.attributes.get("class") or "").split()

    def is_displayed(self):
        return True

    def is_enabled(self):
        if self.gone:
            raise StaleElementReferenceException()
        return True

    def click(self):
        if not self.on_click:
            raise NeedsChrome(f"click on {self.attributes.get('id') or self.tag}")
        self.on_click()

    def _hidden(self):
        """Hidden by itself or by a part around it; the patients are shown by the page's script."""
        own = self.attributes.get("id") != PATIENTS and "display:none" in (self.attributes.get("style") or "").replace(" ", "")
        return own or bool(self.parent and self.parent._hidden())

    def _raw_text(self):
        if self.tag == "br":
            return "\n"
        text = "".join(c._raw_text() if isinstance(c, Element) else _SPACE.sub(" ", c) for c in self.children)
        return f"\n{text}\n" if self.tag in _BLOCKS else f" {text.strip()} " if self.tag in ("td", "th") else text

    @property
    def text(self):
        """The text as Chrome shows it: every block or table row on a line of its own, nothing of a hidden part."""
        if self._hidden():
            return ""
        text = "\n".join(line for line in (_SPACE.sub(" ", part).strip(" ") for part in self._raw_text().split("\n")) if line)
        return text.upper() if self.attributes.get("id") == TITLE else text


class _Tree(HTMLParser):
    """Builds the elements of a page; tolerates end tags that are missing or too many."""
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.root = self.open = Element()
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        element = Element(tag, attrs, self.open)
        self.open.children.append(element)
        if tag not in _VOID:
            self.open = element

    def handle_startendtag(self, tag, attrs):
        self.open.children.append(Element(tag, attrs, self.open))

    def handle_endtag(self, tag):
        element = self.open
        while element.parent and element.tag != tag:
            element = element.parent
        if element.parent:
            self.open = element.parent

    def handle_data(self, data):
        self.open.children.append(data)


def _attributes(tag):
    """The attributes of one tag as written; the first one counts if a name comes twice, as in Chrome."""
    found = {}
    for name, double, single in _ATTRIBUTE.findall(tag):
        found.setdefault(name, html.unescape(double or single))
    return found


class Trailers:
    """
    What the game's script does with trailers: one can be ticked only while a towing vehicle is free for it, and
    takes that one away from the others.
    """
    def __init__(self, vehicles):
        self.vehicles = vehicles  # {vehicle id: attributes}, shared with the page
        self.taken = {}  # towing vehicle -> trailer

    def _tow(self, trailer):
        """The towing vehicle this trailer would get, None if there is none."""
        def free(vehicle_id):
            vehicle = self.vehicles.get(vehicle_id)
            return vehicle and vehicle.get("fms") == AT_STATION and vehicle.get("trailer_vehicle_id", "0") == "0" \
                and vehicle_id not in self.taken
        if trailer.get("tractive_random") != "1":
            fixed = trailer.get("tractive_vehicle_id")
            return fixed if free(fixed) else None
        for type_id in json.loads(trailer.get("possible_tractive") or "[]"):
            fitting = [i for i, v in self.vehicles.items() if v["vehicle_type_id"] == str(type_id) and free(i)]
            same = [i for i in fitting if self.vehicles[i].get("building_id") == trailer.get("building_id")]
            if same or fitting and trailer.get("tractive_building_random") == "1":
                return (same or fitting)[0]
        return None

    def possible(self, vehicle):
        return vehicle.get("trailer") != "1" or vehicle.get("fms") != AT_STATION or self._tow(vehicle) is not None

    def take(self, vehicle_id):
        vehicle = self.vehicles[vehicle_id]
        tow = self._tow(vehicle) if vehicle.get("trailer") == "1" else None
        if tow:
            self.taken[tow] = vehicle_id


class DirectPage:
    """Stands in for the browser while one mission is handled."""
    def __init__(self, session):
        self.session = session
        self.page_source, self.url = "", ""
        self.elements, self.vehicles = [], {}

    # ---------- the calls of a browser ----------

    def get(self, url):
        """Loads a mission page or its help page."""
        answer = self.session.request("GET", url)
        self.url = url
        self.page_source = answer.data.decode("utf-8", "replace") if answer.status == 200 else ""  # else: mission is over
        if PRISONERS_TEXT in self.page_source or EVENT_ITEM in self.page_source:
            raise NeedsChrome("the game's script is needed")
        self.vehicles, self.ticked = {}, []
        self._add_vehicles(self.page_source)
        self.trailers = Trailers(self.vehicles)
        rest = _VEHICLE_TABLE.sub(r"\1\2", _SCRIPTS.sub("", self.page_source))
        self.elements = list(_Tree(rest).root.walk())
        for element in self.elements:
            if element.attributes.get("id") == "mission_alarm_btn":
                element.on_click = lambda button=element: self._alarm(button)
            elif element.has_class("missing_vehicles_load"):
                element.on_click = self._load_more
            elif element.attributes.get("id") == "mission_help" and element.attributes.get("href"):
                element.on_click = lambda link=element: self.get(urljoin(url, link.attributes["href"]))

    def close(self):
        """Forgets the page. Its elements know each other, so they would stay in memory for a while."""
        for element in self.elements:
            element.parent = element.on_click = None
            element.children = []
        self.elements, self.vehicles, self.page_source = [], {}, ""

    def find_elements(self, by, value):
        """Only the questions of the mission logic, see the module text."""
        if by == By.ID:
            return self._where(lambda e: e.attributes.get("id") == value)
        if value == "div[data-requirement-type='vehicles']":
            return self._where(lambda e: e.attributes.get("data-requirement-type") == "vehicles")
        if value == ".mission_patient":
            return self._where(lambda e: e.has_class("mission_patient"))
        if value == PATIENT_ALERT_XPATH:
            return [inner for patient in self._where(lambda e: e.has_class("mission_patient"))
                    for inner in patient.walk() if inner.has_class("alert-danger")]
        if value == HELP_TABLES:
            return self._where(lambda e: e.tag == "div" and e.attributes.get("class") == "col-md-4")
        if value == LOAD_MORE_SELECTOR:
            return self._where(lambda e: e.tag == "a" and e.has_class("missing_vehicles_load"))
        if value == "input.vehicle_checkbox":
            return list(self.vehicles)
        if EVENT_ITEM in value:
            return []  # get() refuses such pages
        raise NeedsChrome(value)

    def find_element(self, by, value):
        if by == By.XPATH and "vehicle_group" in value:  # a tab, all vehicles are read anyway
            raise NoSuchElementException(value)
        found = self.find_elements(by, value)
        if not found:
            raise NoSuchElementException(value)
        return found[0]

    def execute_script(self, script, *arguments):
        if script == CLICK_JS:
            return arguments[0].click()
        if script == READ_BOXES_JS:
            return [[i, v["vehicle_type_id"], v.get("data-distance"), i not in self.ticked and self.trailers.possible(v)]
                    for i, v in self.vehicles.items()]
        if script == TICK_JS:
            return self._tick(arguments[0])
        if script == TYPES_JS:
            return [int(e.attributes["vehicle_type_id"]) for table in self.find_elements(By.ID, arguments[0])
                    for e in table.walk() if e.tag == "a" and e.attributes.get("vehicle_type_id")]
        if script == "return document.readyState":
            return "complete"
        raise NeedsChrome("unknown script")

    # ---------- what happens on the page ----------

    def _where(self, fits):
        return [e for e in self.elements if fits(e)]

    def _add_vehicles(self, source):
        for tag in _CHECKBOX.findall(source):
            vehicle = _attributes(tag)
            if vehicle.get("value"):
                self.vehicles.setdefault(vehicle["value"], vehicle)

    def _tick(self, ids):
        done = []
        for vehicle_id in ids:
            vehicle = self.vehicles.get(vehicle_id)
            if vehicle and vehicle_id not in self.ticked and self.trailers.possible(vehicle):
                self.trailers.take(vehicle_id)
                self.ticked.append(vehicle_id)
                done.append(vehicle_id)
        return done

    def _load_more(self):
        links = self.find_elements(By.CSS_SELECTOR, LOAD_MORE_SELECTOR)
        answer = self.session.request("GET", urljoin(self.url, links[0].attributes["href"]))
        self.elements = [e for e in self.elements if e not in links]
        source = answer.data.decode("utf-8", "replace")
        self._add_vehicles(source)
        for element in _Tree(_VEHICLE_TABLE.sub("", _CHECKBOX.sub("", _SCRIPTS.sub("", source)))).root.walk():
            if element.has_class("missing_vehicles_load"):  # there is a further page
                element.on_click = self._load_more
                self.elements.append(element)

    def _alarm(self, button):
        """Sends the form of the page with the ticked vehicles, as the button does."""
        form = _FORM.search(self.page_source)
        if not form:
            raise NeedsChrome("no alarm form")
        fields = []
        for tag in _INPUT.findall(form.group()):
            field = _attributes(tag)
            kind = field.get("type")
            if field.get("name") and (kind == "hidden" or kind == "radio" and "checked" in field):
                fields.append((field["name"], field.get("value", "")))
        fields += [("vehicle_ids[]", vehicle_id) for vehicle_id in self.ticked]
        self.session.request("POST", urljoin(self.url, _attributes(form.group().split(">")[0])["action"]), fields)
        button.gone = True
