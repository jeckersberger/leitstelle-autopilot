"""
Missing amounts that are not vehicles: 'Uns fehlt: 6000 l. Wasser', 'Fehlendes Personal:
37 Feuerwehrleute', '15x Betreuungshelfer', '150 Sonderlöschmittel', '1 Feuerlöschpumpe'.

Each becomes a capacity need {label: (type_ids, amount, weight)}; `weight(type_id, vehicle_id)`
is what one vehicle contributes (litres in its tank, people on board, ...). dispatch() then
ticks the nearest suitable vehicles until the amount is covered.
"""
import json
import re
import threading

from .paths import VEHICLES_FILE

FIRE_STATION = 0  # building type that hosts normal fire engines
FUSTW, GRUKW, GW_WATER_RESCUE = 32, 50, 64
THW_CREW = [39, 41, 93, 124]  # GKW, MzGW (FGr N), MTW-O, MTW-OV: many seats, no course needed
RESCUE_CREW = [150, 60]        # GW-Bergrettung, GW-San: asked for at searches in the mountains
HORSES = 134                  # Pferdetransporter klein: at least two riders on board
ELW_2 = 34                    # its whole crew has the course "Einsatzleiter 2"
DEKON_P = 53                  # brings its six trained people
GW_HAZMAT = 27                # its whole crew has the course "GW-Gefahrgut"
CREW_CARRIERS = {9, 36}  # LF 16-TS, MTW: bring firefighters although they have no water tank

_crew_lock = threading.Lock()
_crew = {}  # vehicle id -> crew limit set by the player, refreshed from /api/vehicles every cycle


def set_crew(vehicles):
    """
    Call once per cycle with the /api/vehicles list. Vehicles drive with all seats filled from the
    station, unless the player set a lower limit. (assigned_personnel_count is no crew size: it only
    counts people tied to the vehicle and is 1 for most engines with 9 people on board.)
    """
    global _crew
    fresh = {str(v["id"]): v["max_personnel_override"] for v in vehicles if v.get("max_personnel_override")}
    with _crew_lock:
        _crew = fresh


def crew_of(vehicle_id, default):
    with _crew_lock:
        return _crew.get(str(vehicle_id), default)


def _load_types(path=VEHICLES_FILE):
    """{vehicle type id: master data} from data/vehicles.json, {} if it cannot be read."""
    try:
        with open(path, "r", encoding="utf-8") as file:
            return {int(k): v for k, v in json.load(file).items()}
    except (OSError, ValueError):
        return {}


def _number(text):
    return int(text.replace(".", "").replace(",", ""))


class CapacityNeeds:
    """Knows what each vehicle type contributes (water, foam, pumps, people) and parses the texts asking for it."""
    def __init__(self, types=None):
        self.types = _load_types() if types is None else types
        t = self.types
        self.water = {i: v["waterTank"] for i, v in t.items() if (v.get("waterTank") or 0) > 0}
        self.foam = {i: v["foamTank"] for i, v in t.items() if (v.get("foamTank") or 0) > 0}
        self.pumps = [i for i, v in t.items() if (v.get("pumpCapacity") or 0) > 0 and v.get("pumpType") == "fire"]
        self.sewage_pumps = {i: v["pumpCapacity"] for i, v in t.items()
                             if (v.get("pumpCapacity") or 0) > 0 and v.get("pumpType") == "sewage"}
        # fire engines and crew carriers only: RTW, NEF, KTW, cranes ... can also be stationed at a
        # fire station, but must not be sent to fill up firefighters
        self.fire_crew = {i: v.get("maxPersonnel") or v.get("staff", {}).get("max", 0) for i, v in t.items()
                          if FIRE_STATION in (v.get("possibleBuildings") or [])
                          and (i in self.water or i in CREW_CARRIERS)
                          and (v.get("maxPersonnel") or v.get("staff", {}).get("max", 0)) > 0}

    def _seats(self, type_id):
        t = self.types.get(type_id, {})
        return t.get("maxPersonnel") or t.get("staff", {}).get("max", 0)

    def parse(self, text):
        """{label: (type_ids, amount, weight)} for every non-vehicle shortfall in the missing text."""
        text = " ".join((text or "").split())
        needs = {}

        def add(label, pattern, mapping=None, weight=None, ids=None):
            """Adds one need if the text matches; the vehicle types that contribute most come first."""
            match = re.search(pattern, text)
            if match and (mapping or ids):
                amount = _number(match.group(1))
                if amount > 0:
                    type_ids = ids if ids is not None else sorted(mapping, key=lambda i: -mapping[i])
                    needs[label] = (type_ids, amount, weight or (lambda tid, vid, m=mapping: m.get(tid, 0)))

        add("Wasser (l)", r"(\d[\d.]*)\s*l\.?\s*Wasser", self.water)
        add("Sonderlöschmittel (l)", r"(\d[\d.]*)\s*l?\.?\s*Sonderlöschmittel", self.foam)
        add("Pumpenleistung (l/min)", r"(\d[\d.]*)\s*l/min\s*Pumpenleistung", self.sewage_pumps)
        add("Feuerlöschpumpe", r"(\d+)\s*Feuerlöschpumpe", ids=self.pumps, weight=lambda tid, vid: 1)
        add("Feuerwehrleute", r"(\d[\d.]*)\s*Feuerwehr(?:leute|mann|männer|frauen?)", self.fire_crew,
            weight=lambda tid, vid: crew_of(vid, self.fire_crew.get(tid, 0)))
        # 'Fehlendes Personal' names people by their course; the same word can also be a vehicle
        # ('Fehlende Fahrzeuge: 1 GW-Wasserrettung'), so only the personnel part is searched
        part = re.search(r"Fehlendes Personal:(.*?)(?:Fehlende Fahrzeuge|Uns fehlt|$)", text)
        personnel = part.group(1) if part else ""

        def add_people(label, pattern, ids):
            match = re.search(pattern, personnel)
            if match and _number(match.group(1)) > 0:
                needs[label] = (ids(_number(match.group(1))), _number(match.group(1)),
                                lambda tid, vid: crew_of(vid, self._seats(tid)))

        add_people("Wasserretter", r"(\d[\d.]*)x?\s*GW-Wasserrettung", lambda n: [GW_WATER_RESCUE])
        # a GruKw brings nine people, too many when only a few are missing
        add_people("Polizisten", r"(\d[\d.]*)x?\s*Polizist", lambda n: [FUSTW, GRUKW] if n >= 9 else [FUSTW])
        add_people("THW-Kräfte", r"(\d[\d.]*)x?\s*THW", lambda n: THW_CREW)
        add_people("Rettungskräfte", r"(\d[\d.]*)x?\s*Rettungs(?:dienst|kr[aä]ft|sanit)", lambda n: RESCUE_CREW)
        add_people("Einsatzleiter", r"(\d[\d.]*)x?\s*Einsatzleiter 2", lambda n: [ELW_2])
        if not re.search(r"Fehlende Fahrzeuge:[^:]*Dekon-P", text):  # else that vehicle brings them already
            add_people("Dekon-P-Personal", r"(\d[\d.]*)x?\s*(?:Person(?:en)? mit )?Dekon-P", lambda n: [DEKON_P])
        if not re.search(r"Fehlende Fahrzeuge:[^:]*GW-Gefahrgut", text):
            add_people("Gefahrgut-Personal", r"(\d[\d.]*)x?\s*(?:Person(?:en)? mit )?GW-Gefahrgut", lambda n: [GW_HAZMAT])
        match = re.search(r"(\d[\d.]*)x?\s*Reiterstaffel", personnel)
        if match:
            needs["Reiter"] = ([HORSES], _number(match.group(1)), lambda tid, vid: 2)
        # Bt-Kombi: everybody is a Betreuungshelfer; GW-Bt / Bt LKW: one of three
        add("Betreuungshelfer", r"(\d[\d.]*)x?\s*Betreuungshelfer", ids=[131, 130, 133],
            weight=lambda tid, vid: crew_of(vid, 9) if tid == 131 else 1)
        # GW-Bt, Bt LKW, GW-Verpflegung, GW-Küche, LKW 7 Lbw: two Verpflegungshelfer each
        add("Verpflegungshelfer", r"(\d[\d.]*)x?\s*Verpflegungshelfer", ids=[130, 133, 138, 139, 176],
            weight=lambda tid, vid: 2)
        return needs


# labels whose amounts are litres or people, not a number of vehicles
AMOUNT_LABELS = frozenset({"Wasser (l)", "Sonderlöschmittel (l)", "Pumpenleistung (l/min)", "Feuerwehrleute",
                           "Wasserretter", "Polizisten", "THW-Kräfte", "Rettungskräfte", "Reiter", "Einsatzleiter",
                           "Dekon-P-Personal", "Gefahrgut-Personal",
                           "Betreuungshelfer", "Verpflegungshelfer"})

_default = None


def capacity_needs(text):
    global _default
    if _default is None:
        _default = CapacityNeeds()
    return _default.parse(text)
