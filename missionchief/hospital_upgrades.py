"""
Upgrades the player's own hospitals in the allowed area, a few steps per day. Two kinds take turns:

- Beds: only for full hospitals. A level adds one bed, the extension "Großkrankenhaus" ten; the game allows
  that extension for one in five hospitals.
- Departments: a patient who needs one that is missing is driven to a hospital further away. The two basic
  ones come first, the others need them.

Hospitals have no staff, so nothing has to be hired or trained.
"""
import time

from . import activity
from .station_upgrades import DAY, MAX_PAGES, StationUpgrades, extension_offer, level_offer, _extensions, _under_construction

HOSPITAL = 4
MAX_PER_DAY = 3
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

    def add_beds(self, hospitals, all_hospitals):
        """One step for a full hospital: the next level, at the highest level the large hospital."""
        large_left = len(all_hospitals) // HOSPITALS_PER_LARGE - sum(1 for h in all_hospitals if LARGE in _names(h))
        full = [h for h in hospitals if is_full(h) and ((h.get("level") or 0) < MAX_LEVEL or (large_left > 0 and LARGE not in _names(h)))]
        for h in full[:MAX_PAGES]:
            level = h.get("level") or 0
            if level >= MAX_LEVEL:
                done = self._extend("beds", h, LARGE)
                if done is not None:
                    return done
                continue
            offer = level_offer(self.api.get_html(f"/buildings/{h['id']}/expand"), level)
            if offer and self.manager._can_spend(offer[1]):
                return self._buy("beds", h, f"{h['caption']} auf Stufe {level + 1} ausgebaut (alle Betten belegt)",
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

    def run(self, buildings):
        """At most one step per run; the kind that has waited longer comes first."""
        today = [e for e in self.builder.builds if "hospital" in e and time.time() - e["ts"] < DAY]
        if len(today) >= MAX_PER_DAY:
            return False
        own = [b for b in buildings if b["building_type"] == HOSPITAL]
        free = [h for h in self.stations._stations(buildings, {HOSPITAL}) if not _under_construction(h)]
        last = {e["hospital"]: e["ts"] for e in self.builder.builds if "hospital" in e}
        steps = {"beds": lambda: self.add_beds(free, own), "department": lambda: self.add_department(free)}
        try:
            for kind in sorted(steps, key=lambda k: last.get(k, 0)):
                done = steps[kind]()
                if done is not None:
                    return done
        except Exception as e:
            activity.log("error", f"Ausbau der Krankenhäuser fehlgeschlagen: {e}")
        return False
