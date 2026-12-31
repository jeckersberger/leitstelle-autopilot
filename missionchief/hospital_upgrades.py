"""
Upgrades the player's own hospitals in the allowed area, a few steps per day, more while nearly all beds are used:
ambulances without a bed wait and are missing elsewhere. The kinds take turns:

- Beds: only for full hospitals. A level adds one bed (several levels at once while beds are short), the extension
  "Großkrankenhaus" ten; the game allows that extension for one in five hospitals.
- Departments: a patient who needs one that is missing is driven to a hospital further away. The two basic
  ones come first, the others need them.
- New hospitals: one a day at most, only while beds are short and no full one can get more at once. They stand where
  a real one is; without any real one left at a computed site.

Hospitals have no staff, so nothing has to be hired or trained.
"""
import time

from .error_status import step
from .station_builder import building_price
from .station_upgrades import DAY, MAX_PAGES, StationUpgrades, extension_offer, level_offer, _extensions, _under_construction

HOSPITAL = 4
MAX_PER_DAY = 3
MAX_PER_DAY_CROWDED = 12
LEVELS_AT_ONCE = 5   # while beds are short
NEW_EVERY = DAY
NEW_REAL_GAP = 1.0   # km to the next own hospital at a real site
CROWDED = 0.9        # share of all beds in use from which beds are short
MAX_LEVEL = 20
LARGE = "Großkrankenhaus"
HOSPITALS_PER_LARGE = 5
BASE_BEDS, LARGE_BEDS = 10, 10
# department -> the one it needs first
DEPARTMENTS = {
    "Allgemeine Innere": None, "Allgemeine Chirurgie": None,
    "Unfallchirurgie": "Allgemeine Chirurgie", "Kardiologie": "Allgemeine Innere", "Neurologie": "Allgemeine Innere",
    "Neurochirurgie": "Allgemeine Chirurgie", "Gynäkologie": "Allgemeine Chirurgie",
    "Urologie": "Allgemeine Chirurgie", "Kardiochirurgie": "Allgemeine Chirurgie",
}


def _names(hospital, finished=False):
    return {e.get("caption") for e in _extensions(hospital) if not finished or e.get("available", True)}


def beds(hospital):
    """Beds of a hospital, calculated: the game's data only has the number of patients."""
    return BASE_BEDS + (hospital.get("level") or 0) + (LARGE_BEDS if LARGE in _names(hospital, finished=True) else 0)


def is_full(hospital):
    return (hospital.get("patient_count") or 0) >= beds(hospital)


def is_crowded(hospitals):
    """Beds are short: nearly all of them are in use."""
    return bool(hospitals) and sum(h.get("patient_count") or 0 for h in hospitals) >= CROWDED * sum(map(beds, hospitals))


def next_department(hospital):
    """The next department that can be built: basic ones first; None if there is none."""
    has, finished = _names(hospital), _names(hospital, finished=True)
    return next((name for name, needs in DEPARTMENTS.items() if name not in has and (not needs or needs in finished)), None)


class HospitalUpgrades:
    """More beds and missing departments for existing hospitals."""
    def __init__(self, builder):
        """builder: StationBuilder (shares its memory file, prices and spending rules)."""
        self.builder, self.manager, self.api = builder, builder.manager, builder.api
        self.stations = StationUpgrades(builder)

    def _buy(self, kind, hospital, message, offer, method="POST"):
        if not self.manager._act("extension", message, offer["link"], method=method, cost=offer["price"], building=hospital["id"]):
            return False
        self.builder._remember(hospital=kind, building=hospital["id"])
        return True

    def _extend(self, kind, hospital, name):
        """True if built, False if the game refused, None if it is not offered or too expensive now."""
        offer = extension_offer(self.api.get_html(f"/buildings/{hospital['id']}"), name)
        if not offer or not self.manager._can_spend(offer["price"]):
            return None
        return self._buy(kind, hospital, f"Ausbau {name} in {hospital['caption']} gebaut (fertig in {offer['days']} Tagen)", offer)

    def _can_grow(self, hospital, all_hospitals):
        """The hospital can get more beds: a level, or the large extension if the game still allows one."""
        large_left = len(all_hospitals) // HOSPITALS_PER_LARGE - sum(1 for h in all_hospitals if LARGE in _names(h))
        return (hospital.get("level") or 0) < MAX_LEVEL or (large_left > 0 and LARGE not in _names(hospital))

    def add_beds(self, hospitals, all_hospitals, at_once=1):
        """One step for a full hospital: up to `at_once` levels, at the highest level the large hospital."""
        for h in [h for h in hospitals if is_full(h) and self._can_grow(h, all_hospitals)][:MAX_PAGES]:
            level = h.get("level") or 0
            if level >= MAX_LEVEL:
                done = self._extend("beds", h, LARGE)
                if done is not None:
                    return done
                continue
            page = self.api.get_html(f"/buildings/{h['id']}/expand")
            for start in range(min(level + at_once, MAX_LEVEL) - 1, level - 1, -1):  # the price covers all levels up to it
                offer = level_offer(page, start)
                if offer and self.manager._can_spend(offer[1]):
                    return self._buy("beds", h, f"{h['caption']} auf Stufe {start + 1} ausgebaut (alle Betten belegt)",
                                     {"link": offer[0], "price": offer[1]}, method="GET")
        return None

    def add_department(self, hospitals):
        """One missing department: basic ones of all hospitals first, then hospital by hospital from the centre."""
        missing = [(DEPARTMENTS[name] is not None, i, h, name) for i, (h, name) in
                   enumerate((h, next_department(h)) for h in hospitals) if name]
        for _, _, h, name in sorted(missing, key=lambda m: m[:2])[:MAX_PAGES]:
            done = self._extend("department", h, name)
            if done is not None:
                return done
        return None

    def build_new(self, buildings, inside, all_hospitals):
        """A new hospital if the beds in the area are used up and the full ones cannot get more right now."""
        if any(e.get("hospital") == "new" and time.time() - e["ts"] < NEW_EVERY for e in self.builder.builds):
            return None
        if not is_crowded(inside) or any(is_full(h) and not _under_construction(h) and self._can_grow(h, all_hospitals)
                                         for h in inside):
            return None
        site = self.builder._site(buildings, HOSPITAL, {HOSPITAL}, NEW_REAL_GAP)
        price = building_price(self.api.get_html("/buildings/new"), HOSPITAL) if site else None
        if price is None or not self.manager._can_spend(price):
            return None
        return self.builder._build(HOSPITAL, "Krankenhaus", None, site, price, buildings, memory={"hospital": "new"})

    def run(self, buildings):
        """At most one step per run; the kind that has waited longer comes first."""
        today = [e for e in self.builder.builds if "hospital" in e and time.time() - e["ts"] < DAY]
        inside = self.stations._stations(buildings, {HOSPITAL})
        crowded = is_crowded(inside)
        if len(today) >= (MAX_PER_DAY_CROWDED if crowded else MAX_PER_DAY):
            return False
        own = [b for b in buildings if b["building_type"] == HOSPITAL]
        free = [h for h in inside if not _under_construction(h)]
        last = {e["hospital"]: e["ts"] for e in self.builder.builds if "hospital" in e}
        steps = {"beds": lambda: self.add_beds(free, own, LEVELS_AT_ONCE if crowded else 1), "department": lambda: self.add_department(free),
                 "new": lambda: self.build_new(buildings, inside, own)}
        with step("Ausbau der Krankenhäuser"):
            for kind in sorted(steps, key=lambda k: last.get(k, 0)):
                done = steps[kind]()
                if done is not None:
                    return done
        return False
