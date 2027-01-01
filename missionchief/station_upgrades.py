"""
Upgrades existing stations in the allowed area, a few per day:

1. Extensions that open up a new ability. `gap` spreads them: no second one of a kind within that
   distance (0 = every station). Each gets its first vehicle once the extension is finished.
2. Levels (one parking space each): only for full stations and only while a level is cheap. Only if a kind the station
   has is mostly on the road and the people for one more are there; the next run buys that vehicle.

Kinds take turns, so one long list (e.g. 20 SEG) does not hold up the others.
"""
import re
import time
from collections import Counter

from . import placement, station_needs
from .error_status import step
from .staff import in_class
from .station_builder import DAY, _DAYS_RE, _EXT_LINK_RE, _NAME_RE, _ROW_RE
from .vehicle_buyer import buy_link, free_personnel

MAX_EXTENSIONS_PER_DAY = 4
MAX_LEVELS_PER_DAY = 3
MAX_LEVEL_PRICE = 160_000  # the price per level climbs up to over a million
MAX_PAGES = 4  # station pages opened per kind and run
SAME_SPACE = {"Windenrettung"}  # extensions that bring no parking space: only for stations with a free one
LEVEL_TYPES = {0, 2, 6, 15, 25, 29}  # station types whose parking spaces come from the level

# building type, extension name, gap (km), first vehicle
EXTENSIONS = [
    (5, "Windenrettung", 0, 157),                # RTH Winde
    (12, "Führung", 0, 59),                      # ELW 1 (SEG)
    (6, "Motorradstaffel", 10, 95),              # Polizeimotorrad
    (0, "Tierrettung", 15, 185),                 # GW-Tierrettung
    (12, "Sanitätsdienst", 0, 60),               # GW-San
    (0, "Bahnrettung", 15, 162),                 # RW-Schiene
    (6, "Autobahnpolizei", 15, 184),             # FuStW (AP)
    (0, "Wald- und Vegetationsbrandbekämpfung", 12, 187),  # TLF 3000 W
    (12, "SEG Drohne", 15, 127),                 # GW-UAS
    (0, "Verpflegungsdienst", 15, 138),          # GW-Verpflegung
    (6, "Dienstgruppenleitung", 6, 103),         # FuStW (DGL)
    (12, "Technik und Sicherheit", 15, 171),     # GW-TeSi
    (9, "Fachgruppe Logistik-Verpflegung", 15, 176),  # LKW 7 Lbw (FGr Log-V)
    (25, "Höhenrettung", 0, 158),                # GW-Höhenrettung (Bergrettung)
    (6, "Kriminalpolizei", 8, 98),               # Zivilstreifenwagen
    (9, "Trupp Unbemannte Luftfahrtsysteme", 20, 125),  # MTW-Tr UL
    (12, "Betreuungs- und Verpflegungsdienst", 10, 131),  # Bt-Kombi
    (6, "Diensthundestaffel", 12, 94),           # DHuFüKW
    (0, "Drohneneinheit", 12, 126),              # MTF Drohne
    (17, "MEK: 2. Zug", 0, 81),                  # MEK - ZF
    (9, "2. Technischer Zug: Zugtrupp", 0, 40),  # MTW-TZ
    (9, "Fachgruppe Elektroversorgung", 15, 112),  # NEA200
    (0, "Netzersatzanlage 50", 15, 111),         # NEA50
]

_LEVEL_RE = re.compile(r'href="(/buildings/\d+/expand_do/credits\?level=(\d+))"[^>]*>\s*Ausbauen \(([\d.]+) Credits\)')


def extension_offer(page, name):
    """{link, price, days} of a buyable extension, credits only; None if it is not offered."""
    for row in _ROW_RE.findall(page or ""):
        caption, link = _NAME_RE.search(row), _EXT_LINK_RE.search(row)
        if caption and link and caption.group(1).strip() == name and "disabled" not in link.group(1):
            days = _DAYS_RE.search(re.sub(r"<[^>]+>", " ", row))
            return {"link": link.group(2).replace("&amp;", "&"), "price": int(link.group(3).replace(".", "")),
                    "days": int(days.group(1)) if days else 7}
    return None


def level_offer(page, level):
    """(link, price) of the next level, None if it is not offered for credits."""
    for link, number, price in _LEVEL_RE.findall(page or ""):
        if int(number) == level:
            return link, int(price.replace(".", ""))
    return None


def _extensions(building):
    return [e for e in building.get("extensions") or [] if isinstance(e, dict)]


def _under_construction(building):
    return any(not e.get("available", True) for e in _extensions(building))


class StationUpgrades:
    """Improves existing stations: extensions, their vehicles and higher levels for full stations."""
    def __init__(self, builder):
        """builder: StationBuilder (shares its memory file, prices and spending rules)."""
        self.builder = builder
        self.manager, self.api, self.types = builder.manager, builder.api, builder.types

    def _today(self, key):
        return sum(1 for e in self.builder.builds if key in e and time.time() - e["ts"] < DAY)

    def _stations(self, buildings, kinds):
        """Stations of these types in the allowed area, the ones closest to the centre first."""
        core, area = placement.core_area(buildings), placement.main_area(buildings)
        if not core:
            return []
        seen = {e["ready_id"] for e in self.builder.builds if "ready_id" in e}
        new = lambda b: (b.get("caption") or "").endswith("(Bot)") and b["id"] not in seen  # still waits for its first vehicle
        found = [b for b in buildings if b["building_type"] in kinds and (b.get("enabled", True) or new(b))
                 and area.contains(b["latitude"], b["longitude"])]
        return sorted(found, key=lambda b: placement._km(core[0], core[1], b["latitude"], b["longitude"]))

    # ---------- extensions ----------

    def _hosts(self, buildings, vehicles, kind, name, gap, vehicle):
        """Stations that may get the extension: do not have it, enough free people, far enough from the next one."""
        owners = [b for b in buildings if any(e.get("caption") == name for e in _extensions(b))]
        crew = self.types[vehicle]["staff"].get("max") or 0
        free, parked = free_personnel(buildings, vehicles, self.types), Counter(v["building_id"] for v in vehicles)
        return [b for b in self._stations(buildings, {kind})
                if b not in owners and not _under_construction(b) and free[b["id"]] >= crew
                and (name not in SAME_SPACE or parked[b["id"]] <= (b.get("level") or 0))
                and (not gap or placement._nearest(b["latitude"], b["longitude"], owners) >= gap)]

    def extend(self, buildings, vehicles):
        """Buys at most one extension per run: the kind that has waited longest and has a station for it."""
        if self._today("upgrade") >= MAX_EXTENSIONS_PER_DAY:
            return False
        last = {(e["kind"], e["upgrade"]): e["ts"] for e in self.builder.builds if "upgrade" in e}
        stations = sum(map(station_needs.is_basic, buildings))
        for kind, name, gap, vehicle in sorted(EXTENSIONS, key=lambda x: last.get((x[0], x[1]), 0)):
            if stations < station_needs.EXTENSION_FROM.get(name, station_needs.LATE):
                continue  # hardly any mission needs it yet
            if self.manager.own_only and not station_needs.can_train(self.types[vehicle], buildings):
                continue  # it would stand empty
            for host in self._hosts(buildings, vehicles, kind, name, gap, vehicle)[:MAX_PAGES]:
                offer = extension_offer(self.api.get_html(f"/buildings/{host['id']}"), name)
                if not offer or not self.manager._can_spend(offer["price"]):
                    continue
                if self.manager._act("extension", f"Ausbau {name} in {host['caption']} gebaut (fertig in {offer['days']} Tagen)",
                                     offer["link"], cost=offer["price"], building=host["id"]):
                    self.builder._remember(upgrade=name, kind=kind, building=host["id"], first_vehicle=vehicle)
                    return True
                return False
        return False

    def outfit(self, buildings, vehicles, special):
        """First vehicle for finished extensions; if its crew needs a course it is planned (train, then buy)."""
        by_id = {b["id"]: b for b in buildings}
        free = free_personnel(buildings, vehicles, self.types)
        for entry in self.builder.builds:
            station = by_id.get(entry.get("building"))
            if "upgrade" not in entry or entry.get("equipped") or not station or self.manager.dry_run:
                continue
            if not any(e.get("caption") == entry["upgrade"] and e.get("available", True) for e in _extensions(station)):
                continue  # still being built
            type_id = entry["first_vehicle"]
            vehicle = self.types[type_id]
            if special and type_id in special.courses:
                special.plan_for_station(type_id, station)
                self.builder._equipped(entry)
                continue
            if free[station["id"]] < (vehicle["staff"].get("max") or 0) or not self.manager._can_spend(vehicle["credits"]):
                continue
            link = buy_link(self.api.get_html(f"/buildings/{station['id']}/vehicles/new"), type_id)
            if link and free[station["id"]] - in_class(self.api, station["id"]) < (vehicle["staff"].get("max") or 0):
                continue  # bought when they are back from their course
            if link and self.manager._act("purchase", f"{vehicle['caption']} gekauft für {station['caption']} ({entry['upgrade']})",
                                          link, method="GET", cost=vehicle["credits"], building=station["id"], vehicle_type=type_id):
                self.builder._equipped(entry)

    # ---------- levels ----------

    def _kinds(self, station, vehicles):
        """Vehicle types of the station, the one that is on the road most first."""
        own = {v["vehicle_type"] for v in vehicles if v["building_id"] == station["id"]}
        return sorted((i for i in own if (self.types.get(i) or {}).get("credits")),
                      key=lambda i: (station_needs.idle_share(vehicles, {i}), i))

    def fill_levels(self, buildings, vehicles, special):
        """One more vehicle for every parking space the bot paid for, however many of the kind stand idle now."""
        if self.manager.dry_run:
            return
        by_id = {b["id"]: b for b in buildings}
        for entry in self.builder.builds:
            station = by_id.get(entry.get("building"))
            if "level" not in entry or entry.get("equipped") or not station:
                continue
            planned = special.virtual_vehicles() if special else []
            everything = vehicles + planned
            if sum(v["building_id"] == station["id"] for v in everything) > (station.get("level") or 0):
                self.builder._equipped(entry)
                continue
            free = free_personnel(buildings, everything, self.types)[station["id"]]
            if free > 0:
                free -= in_class(self.api, station["id"])
            page = self.api.get_html(f"/buildings/{station['id']}/vehicles/new")
            for type_id in self._kinds(station, vehicles):
                vehicle, link = self.types[type_id], buy_link(page, type_id)
                if not link or free < (vehicle["staff"].get("max") or 0):
                    continue
                if special and type_id in special.courses:
                    special.plan_for_station(type_id, station)
                    self.builder._equipped(entry)
                elif self.manager._can_spend(vehicle["credits"]) and self.manager._act(
                        "purchase", f"{vehicle['caption']} gekauft für {station['caption']} (neuer Stellplatz)", link,
                        method="GET", cost=vehicle["credits"], building=station["id"], vehicle_type=type_id):
                    self.builder._equipped(entry)
                else:
                    continue
                break

    def raise_level(self, buildings, vehicles):
        """One level for the full station with the lowest level that can use another vehicle, if that level is cheap."""
        if self._today("level") >= MAX_LEVELS_PER_DAY:
            return False
        count = {}
        for v in vehicles:
            count[v["building_id"]] = count.get(v["building_id"], 0) + 1
        full = [b for b in self._stations(buildings, LEVEL_TYPES) if count.get(b["id"], 0) > (b.get("level") or 0)]
        free = free_personnel(buildings, vehicles, self.types)
        full = [b for b in full if any(station_needs.idle_share(vehicles, {i}) < station_needs.ENOUGH_IDLE
                                       and free[b["id"]] >= (self.types[i]["staff"].get("max") or 0)
                                       for i in self._kinds(b, vehicles)[:1])]
        for b in sorted(full, key=lambda b: b.get("level") or 0)[:MAX_PAGES]:
            level = b.get("level") or 0
            offer = level_offer(self.api.get_html(f"/buildings/{b['id']}/expand"), level)
            if not offer or offer[1] > MAX_LEVEL_PRICE or not self.manager._can_spend(offer[1]):
                continue
            if self.manager._act("extension", f"{b['caption']} auf Stufe {level + 1} ausgebaut (neuer Stellplatz)",
                                 offer[0], method="GET", cost=offer[1], building=b["id"]):
                self.builder._remember(level=level + 1, building=b["id"])
                return True
            return False
        return False

    def run(self, buildings, vehicles, special=None, hold=False):
        """All upgrade steps of one run; an error in one step does not stop the others."""
        for number, action in enumerate((lambda: self.outfit(buildings, vehicles, special),
                     lambda: self.fill_levels(buildings, vehicles, special), lambda: hold or self.extend(buildings, vehicles),
                     lambda: hold or self.raise_level(buildings, vehicles))):
            with step(f"Ausbau bestehender Wachen {number}", "Ausbau bestehender Wachen"):
                action()
