"""
The first cell, hospital and school of a small account. They bring no missions of their own and cost as much as several
stations, so they are only built when the missions the account gets ask for them:

- cell: a police car reported that no cell takes its prisoner
- hospital: a few patients a day were taken to one, even if the alliance still has room: the own one is closer and the
  alliance pays for using it (building_share.py)
- school: the vehicles missing most often need a crew with a course and the alliance has none open for it

Cells the alliance shares show up as targets of the cars, so none is built while those are enough.
"""
import json
import time

from .fleet import unserved_demand
from .hospital_upgrades import HOSPITAL, NEW_REAL_GAP
from .paths import NO_TARGET_FILE
from .station_builder import building_price
from .station_needs import can_train, schools_for
from .station_upgrades import DAY, _under_construction, extension_offer
from .vehicle_choice import to_buy

POLICE_STATIONS = {6, 19}
SCHOOL_NAMES = {1: "Feuerwehrschule", 3: "Rettungsschule", 8: "Polizeischule", 10: "THW-Schule"}
MIN_REPORTS = 3    # within a day; a single one can be a hospital that was full for a moment
CELL_EVERY = 8 * DAY  # a cell takes 7 days to build


def _load(path):
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in entries if time.time() - e["ts"] < DAY]


def remember_transports(kinds, path=None):
    """kinds: what happened to each waiting car (sprechwunsch.py); kept are patients and cars that found no place."""
    kinds = [k for k in kinds if k in ("patient", "no hospital", "no cell")]
    if kinds:
        path = path or NO_TARGET_FILE
        path.write_text(json.dumps((_load(path) + [{"ts": time.time(), "kind": k} for k in kinds])[-200:]), encoding="utf-8")


def reports(kind, path=None):
    """How many times cars reported this within the last day."""
    return sum(e["kind"] == kind for e in _load(path or NO_TARGET_FILE))


class FirstNeeds:
    """Builds what the missions ask for; `saving` is set to (what, price) while the money is not there yet."""
    def __init__(self, manager, builder):
        self.manager, self.api, self.types, self.builder = manager, manager.api, manager.vehicle_types, builder
        self.saving = None

    def _affordable(self, what, price):
        if self.manager._can_spend(price):
            return True
        self.saving = (what, price)
        return False

    def cell(self, buildings):
        """One cell at the police station with the fewest."""
        stations = [b for b in buildings if b["building_type"] in POLICE_STATIONS and b.get("enabled", True)]
        recent = any("cell" in e and time.time() - e["ts"] < CELL_EVERY for e in self.builder.builds)
        if recent or any(map(_under_construction, stations)) or reports("no cell") < MIN_REPORTS:
            return
        for b in sorted(stations, key=lambda b: len(b.get("extensions") or [])):
            offer = extension_offer(self.api.get_html(f"/buildings/{b['id']}"), "Zelle")
            if not offer:
                continue
            if self._affordable(f"Zelle in {b['caption']}", offer["price"]) and self.manager._act(
                    "extension", f"Zelle in {b['caption']} gebaut (kein Platz für Gefangene)", offer["link"],
                    cost=offer["price"], building=b["id"]):
                self.builder._remember(cell=True, building=b["id"])
            return

    def hospital(self, buildings):
        """The first hospital; more beds and departments follow in hospital_upgrades.py."""
        if any(b["building_type"] == HOSPITAL for b in buildings) or not (
                reports("no hospital") or reports("patient") >= MIN_REPORTS):
            return
        price = building_price(self.api.get_html("/buildings/new"), HOSPITAL)
        site = price and self.builder._site(buildings, HOSPITAL, {HOSPITAL}, NEW_REAL_GAP)
        if site and self._affordable("erstes Krankenhaus (eigene Patienten)", price):
            self.builder._build(HOSPITAL, "Krankenhaus", None, site, price, buildings, memory={"hospital": "new"})

    def wanted_school(self, buildings, vehicles):
        """
        (school type, vehicle type) if the vehicle that is missing most needs a course no own school offers. As long as others
        are missing more often, the money is better spent on those.
        """
        demand = unserved_demand(self.manager.shortages.demand(), vehicles)
        missing = {}
        for ids, amount in demand.values():
            type_id = to_buy(ids)[0] if ids else None
            if type_id in self.types:
                missing[type_id] = missing.get(type_id, 0) + amount
        if not missing:
            return None
        type_id = max(missing, key=missing.get)
        if can_train(self.types[type_id], buildings, self.manager.open_courses):
            return None
        return min(schools_for(self.types[type_id])), type_id

    def school(self, buildings, vehicles):
        wanted = self.wanted_school(buildings, vehicles)
        if not wanted:
            return
        school_type, type_id = wanted
        price = building_price(self.api.get_html("/buildings/new"), school_type)
        reason = f"für {self.types[type_id]['caption']}, fehlt bei Einsätzen am meisten"
        if price and self._affordable(f"{SCHOOL_NAMES[school_type]} ({reason})", price):
            self.manager._build_school(school_type, [], buildings, reason, price)

    def run(self, buildings, vehicles):
        """The cheapest one first; while the account saves for one, nothing after it is bought."""
        for action in (lambda: self.cell(buildings), lambda: self.hospital(buildings), lambda: self.school(buildings, vehicles)):
            action()
            if self.saving:
                return
