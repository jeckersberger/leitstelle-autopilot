"""
Builds what is missing around the main areas (placement.py):

1. Extensions: a vehicle type is short, but no station has a slot for it -> buy the extension that adds one.
2. Stations: fire / rescue / police stations missing inside the allowed area.
3. Special stations (mountain rescue, SEG, water rescue ...): a few per day, the kinds take turns.

Sites are those of real stations in the player's region (real_stations.py) and carry their names; fire, rescue and
police stations are all built, however close they are, special ones keep half their minimum distance. Where the
zone has none left for a kind, it goes next to a fitting real place (INSTEAD), e.g. special police to a police station.

New stations bring new missions, so they come last (vehicles and extensions first) and are limited per
day. They start hiring right after they are built and are switched to ready once crew and vehicle are there: the game
creates special stations as "Nicht Einsatzbereit". Payment is always credits, prices are read from the game right before buying.
"""
import json
import re
import time

from . import activity, build_zone, placement, real_stations, station_needs
from .error_status import step
from .paths import RUNTIME_DIR
from .vehicle_buyer import buy_link, free_personnel

BUILDS_FILE = RUNTIME_DIR / "builds.json"
DAY = 86400
MAX_STATIONS_PER_DAY = 10  # all kinds together
START_PEOPLE = 10  # new stations keep hiring up to this many people (at least two crews of the first vehicle)
MAX_PAGES = 8  # station pages opened per run while looking for an extension
MAX_NAME = 34  # characters of a real station's name
BUILD_MEMORY = 30 * DAY
EXTENSION_SPARE_DAYS = 1  # after the building time, before the same extension may be bought elsewhere

# building type, small variants that cover the same need, name, first vehicle
KINDS = [
    (2, {2, 20}, "Rettungswache", 28),   # RTW
    (6, {6, 19}, "Polizeiwache", 32),    # FuStW
    (0, {0, 18}, "Feuerwache", 30),      # HLF 20, chosen in the building form
]

AFTER_EXTENSION = {157}  # first vehicles the station can only buy after an extension (station_upgrades.py plans them)
START_VEHICLES = (30, 90, 0, 7, 1, 8, 6)  # HLF 20, HLF 10, LF 20, LF 20/16, LF 10, LF 10/6, LF 8/6: best one first

# At most one of these per run (every 30 minutes). Left out: rescue at sea (needs the coast), kinds where one station covers the area.
MAX_SPECIAL_PER_DAY = 4  # of MAX_STATIONS_PER_DAY
SMALL, SPECIAL_SHARE = 50, 6  # below SMALL fire, police and rescue stations: one special station for six of them
# Types the game had when this was written. A newer one is added to the special kinds by itself (new_kinds).
KNOWN_TYPES = range(30)
NEW_KIND_GAP = 15.0
INSTEAD_GAP = 5.0  # km between normal stations at places of another kind
SPECIAL_KINDS = [  # building type, types that cover the same need, name, minimum distance (km), first vehicle
    (25, {25}, "Bergrettungswache", 12.0, 150),    # GW-Bergrettung
    (12, {12}, "SEG", 8.0, 58),                    # KTW Typ B
    (15, {15}, "Wasserrettung", 12.0, 64),         # GW-Wasserrettung
    (21, {21}, "Rettungshundestaffel", 15.0, 91),  # Rettungshundefahrzeug
    (9, {9}, "THW", 10.0, 39),                     # GKW
    (29, {29}, "Autobahnpolizei", 20.0, 184),      # FuStW (AP)
    (11, {11}, "Bereitschaftspolizei", 15.0, 50),  # GruKw
    (17, {17}, "Polizei-Sondereinheiten", 20.0, 81),  # MEK - ZF
    (5, {5}, "Rettungshubschrauber-Station", 25.0, 157),  # RTH Winde, after the extension for it
]

# building type -> types whose real places it may use, best one first, where the zone has no free real station of the kind.
# The real ones come first, but they must never stop the account from growing.
INSTEAD = {0: (2, 6), 2: (12, 4, 0), 4: (2, 12, 0), 5: (4, 2, 0), 6: (0,), 9: (0,), 11: (6, 0), 12: (2, 4, 0), 15: (0,),
           17: (11, 6, 0), 21: (12, 2, 0), 25: (0,), 29: (6, 0)}
INSTEAD_NEW = (2, 0)  # kinds the game got later
EMPTY_KM = 1.0  # places without an own building this close are taken first
BESIDE_KM = 0.2  # next to that place, so that the stations do not lie on top of each other

_ROW_RE = re.compile(r"<tr[^>]*>(?:(?!</tr>).)*</tr>", re.S)
_EXT_LINK_RE = re.compile(r'<a class="([^"]*)"[^>]*href="(/buildings/\d+/extension/credits/\d+[^"]*)"[^>]*>\s*([\d.]+) Credits')
_VEHICLES_RE = re.compile(r'class="allowed-vehicle-types">\s*Fahrzeuge?:(.*?)</div>', re.S)
_DAYS_RE = re.compile(r"(\d+)\s*Tage?\b")
_NAME_RE = re.compile(r"<b>(.*?)</b>", re.S)


def building_price(form, building_type):
    """Credits price from /buildings/new, None if the type is not offered."""
    for tag in re.findall(r"<input[^>]*>", form or ""):
        if f'id="build_credits_{building_type}"' in tag:
            match = re.search(r'value="Bauen ([\d.]+) Credits"', tag)
            return int(match.group(1).replace(".", "")) if match else None
    return None


def start_vehicle(form, wanted):
    """First vehicle of a fire station: the wanted one if the game offers it (small accounts get no HLF), else the best offered."""
    select = re.search(r'<select[^>]*name="building\[start_vehicle_feuerwache\]".*?</select>', form or "", re.S)
    offered = [int(n) for n in re.findall(r'<option[^>]*value="(\d+)"', select.group(0))] if select else []
    return next((v for v in (wanted, *START_VEHICLES) if v in offered), wanted)


def new_kinds(form, vehicle_types):
    """
    Kinds of stations the game got after this version of the bot: entries like SPECIAL_KINDS. Only those with
    a vehicle whose crew needs no course; the cheapest one becomes the first vehicle.
    """
    kinds = []
    for number in sorted({int(n) for n in re.findall(r'id="build_credits_(\d+)"', form or "")} - set(KNOWN_TYPES)):
        first = [(v["credits"], i) for i, v in vehicle_types.items() if number in (v.get("possibleBuildings") or [])
                 and v.get("credits") and v["staff"].get("max") and not v["staff"].get("training")]
        name = re.search(rf'<option[^>]*value="{number}"[^>]*>([^<]+)', form)
        if first:
            kinds.append((number, {number}, name.group(1).strip() if name else f"Wache Typ {number}", NEW_KIND_GAP, min(first)[1]))
    return kinds


def extensions_for(page, caption):
    """Buyable extensions of a building page that add a slot for the vehicle: [{name, link, price, days}]."""
    result = []
    for row in _ROW_RE.findall(page or ""):
        vehicles, link = _VEHICLES_RE.search(row), _EXT_LINK_RE.search(row)
        if not vehicles or not link or "disabled" in link.group(1):
            continue
        names = {n.strip() for n in re.split(r",| und ", re.sub(r"<[^>]+>", ",", vehicles.group(1)))}
        if caption not in names:
            continue
        days, name = _DAYS_RE.search(re.sub(r"<[^>]+>", " ", row)), _NAME_RE.search(row)
        result.append({"name": name.group(1).strip() if name else "Ausbau", "days": int(days.group(1)) if days else 7,
                       "link": link.group(2).replace("&amp;", "&"), "price": int(link.group(3).replace(".", ""))})
    return result


class StationBuilder:
    """Builds new stations within the daily limits and gives them their first vehicle and staff."""
    def __init__(self, manager, vehicle_types, path=None):
        """manager: TrainingManager (api, dry_run, _can_spend, _act)."""
        self.manager = manager
        self.api = manager.api
        self.types = vehicle_types
        self.path = path or BUILDS_FILE
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            entries = []
        self.builds = [e for e in entries if time.time() - e["ts"] < BUILD_MEMORY or "ready_id" in e or "shared_id" in e]
        self.real_stations = False  # loaded when a site is needed; None = not available in this run

    def _remember(self, **entry):
        if not self.manager.dry_run:
            self.builds.append({"ts": time.time(), **entry})
            self.path.write_text(json.dumps(self.builds, ensure_ascii=False), encoding="utf-8")

    # ---------- extensions ----------

    def extend_for(self, type_ids, buildings):
        """
        One extension per vehicle type that has no free slot; waits until the last one is finished. Types that
        need the same extension share it.
        """
        area = placement.main_area(buildings)
        running = {e["name"]: e for e in self.builds if "extension_for" in e and e.get("name") and time.time() < e["ready"]}
        for type_id in dict.fromkeys(type_ids):
            if any(e.get("extension_for") == type_id and time.time() < e["ready"] for e in self.builds):
                continue
            vehicle = self.types[type_id]
            hosts = [b for b in buildings if b["building_type"] in (vehicle.get("possibleBuildings") or [])
                     and area.contains(b["latitude"], b["longitude"])
                     and not any(isinstance(e, dict) and not e.get("available", True) for e in b.get("extensions", []))]
            hosts.sort(key=lambda b: -area.density(b["latitude"], b["longitude"]))
            for host in hosts[:MAX_PAGES]:
                offers = extensions_for(self.api.get_html(f"/buildings/{host['id']}"), vehicle["caption"])
                if not offers:
                    continue
                offer = min(offers, key=lambda o: o["price"])
                if offer["name"] in running:
                    same = running[offer["name"]]
                    self._remember(extension_for=type_id, name=offer["name"], building=same["building"], ready=same["ready"])
                    break
                if self.manager._can_spend(offer["price"]) and self.manager._act(
                        "extension", f"Ausbau {offer['name']} in {host['caption']} gebaut (Stellplatz für {vehicle['caption']})",
                        offer["link"], cost=offer["price"], building=host["id"], vehicle_type=type_id):
                    running[offer["name"]] = {"building": host["id"],
                                              "ready": time.time() + (offer["days"] + EXTENSION_SPARE_DAYS) * DAY}
                    self._remember(extension_for=type_id, name=offer["name"], **running[offer["name"]])
                break

    def extension_vehicles(self, vehicles):
        """Vehicles the running extensions are meant for, as plans: their crew can be trained while it is built."""
        owned = {(v["building_id"], v["vehicle_type"]) for v in vehicles}
        return [{"building_id": e["building"], "vehicle_type": e["extension_for"], "planned": True} for e in self.builds
                if "extension_for" in e and (e["building"], e["extension_for"]) not in owned]

    # ---------- stations ----------

    def _site(self, buildings, building_type, same_kind, gap, full_gap=INSTEAD_GAP):
        """
        (lat, lng, distance_from_centre_km, name) of a real station `gap` km from the own ones, None if there is none.
        Next to the place of another kind (INSTEAD) the name is None and `full_gap` is kept.
        """
        if self.real_stations is False:
            self.real_stations = real_stations.load(buildings)
        if self.real_stations is None:
            return None
        real = [s for s in self.real_stations if s["type"] == building_type]
        site = placement.real_site(buildings, same_kind, gap, real)
        if site:
            return site
        if building_type in {k[0] for k in KINDS} and build_zone.can_grow():
            return None  # the larger zone brings real ones
        places = [[s for s in self.real_stations if s["type"] == other] for other in INSTEAD.get(building_type, INSTEAD_NEW)]
        empty = [[s for s in kind if placement._nearest(s["lat"], s["lng"], buildings) >= EMPTY_KM] for kind in places]
        for stations in empty + places:  # rather the next village than next door to an own station
            site = placement.real_site(buildings, same_kind, full_gap, stations)
            if site:
                return (*placement.beside(site[0], site[1], BESIDE_KM, building_type), site[2], None)
        return None

    def build_stations(self, buildings):
        """Fills the gaps in the zone, cheapest kind first; without any gap left the zone grows. Returns the number built."""
        today = self._built_today()
        form, built, known, full = None, 0, list(buildings), True
        for building_type, same_kind, label, first_vehicle in KINDS:
            while True:
                site = self._site(known, building_type, same_kind, placement.SAME_PLACE_KM)
                if not site:
                    break
                full = False
                if today + built >= MAX_STATIONS_PER_DAY:
                    break
                form = form or self.api.get_html("/buildings/new")
                price = building_price(form, building_type)
                if price is None or not self.manager._can_spend(price):
                    break
                if not self._build(building_type, label, first_vehicle, site, price, known):
                    return built
                known.append({"id": None, "caption": self.last_name, "building_type": building_type, "latitude": site[0], "longitude": site[1]})
                built += 1
                if not self.manager.dry_run:
                    form = None  # the next station of a kind may cost more
        if full and buildings and self.real_stations is not None:  # the next run builds in the new strip
            build_zone.grow()
        return built

    def _built_today(self, special=None):
        return sum(1 for e in self.builds if "station" in e and special in (None, bool(e.get("special")))
                   and time.time() - e["ts"] < DAY)

    def build_special(self, buildings):
        """One special station per run: the kind the bot has not built for the longest time comes first."""
        if self._built_today(special=True) >= MAX_SPECIAL_PER_DAY or self._built_today() >= MAX_STATIONS_PER_DAY:
            return False
        last = {e["building_type"]: e["ts"] for e in self.builds if e.get("special")}
        stations = sum(map(station_needs.is_basic, buildings))
        kinds = {k[0] for k in SPECIAL_KINDS}
        if stations < SMALL and sum(b["building_type"] in kinds for b in buildings) * SPECIAL_SHARE >= stations:
            return False  # a small account needs its basic stations first
        form = self.api.get_html("/buildings/new")
        for building_type, same_kind, label, gap, first_vehicle in sorted(SPECIAL_KINDS + new_kinds(form, self.types), key=lambda k: last.get(k[0], 0)):
            if stations < station_needs.SPECIAL_FROM.get(building_type, station_needs.LATE):
                continue  # hardly any mission needs it yet
            if self.manager.own_only and not station_needs.can_train(self.types[first_vehicle], buildings):
                continue  # it would stand empty
            site = self._site(buildings, building_type, same_kind, gap / 2, gap)
            if not site:
                continue
            price = building_price(form, building_type)
            if price is not None and self.manager._can_spend(price):
                return self._build(building_type, label, first_vehicle, site, price, buildings, special=True)
        return False

    def _build(self, building_type, label, first_vehicle, site, price, buildings, special=False, memory=None):
        """
        Builds one station (credits, never coins) at `site` and remembers it; True if it worked.
        site: (lat, lng, distance to the centre, real name or None)
        memory: what to remember instead of a station that needs people and a vehicle (hospitals)
        """
        lat, lng, dist, real_name = site
        by_distance = sorted(buildings, key=lambda b: placement._km(lat, lng, b["latitude"], b["longitude"]))
        near = by_distance[0]
        control_room = next((b["leitstelle_building_id"] for b in by_distance if b.get("leitstelle_building_id")), "")
        number = sum(1 for b in buildings if b["building_type"] == building_type) + 1
        name = f"{real_name[:MAX_NAME].strip()} (Bot)" if real_name else f"{label} {number} (Bot)"
        if name in {b.get("caption") for b in buildings}:  # the name identifies the station later on
            name = name.replace(" (Bot)", f" {number} (Bot)")
        fields = [("utf8", "✓"), ("building[building_type]", str(building_type)), ("building[name]", name),
                  ("building[latitude]", f"{lat:.6f}"), ("building[longitude]", f"{lng:.6f}"),
                  ("building[address]", ""), ("build_with_coins", ""), ("build_as_alliance", ""),
                  ("building[leitstelle_building_id]", str(control_room))]
        if building_type == 0:
            first_vehicle = start_vehicle(self.api.get_html("/buildings/new"), first_vehicle)
            fields.append(("building[start_vehicle_feuerwache]", str(first_vehicle)))
        fields.append(("commit", "Bauen"))
        ok = self.manager._act("station", f"{'Neues Krankenhaus' if memory else 'Neue Wache'} gebaut: {name}, {dist:.1f} km vom Zentrum, nahe {near.get('caption', '?')}",
                               "/buildings", fields=fields, cost=price, building_type=building_type,
                               lat=round(lat, 5), lng=round(lng, 5))
        self.last_name = name
        if ok and memory:
            self._remember(**memory, lat=round(lat, 6), lng=round(lng, 6))
        elif ok:
            extra = {"special": True, "building_type": building_type} if special else {}
            self._remember(station=name, first_vehicle=first_vehicle, lat=round(lat, 6), lng=round(lng, 6), **extra)
        return ok

    def equip(self, buildings, vehicles, special=None):
        """
        First vehicle for stations built by the bot that are still empty. If its crew needs a course,
        a plan is stored instead (special_vehicles.py): train first, then buy.
        """
        free = free_personnel(buildings, vehicles, self.types)
        used = {v["building_id"] for v in vehicles}
        ours = {e["station"]: e for e in self.builds if "station" in e and not e.get("equipped")}
        for b in buildings:
            entry = ours.get(b["caption"])
            if not entry or b["id"] in used:
                continue
            type_id = entry["first_vehicle"]
            vehicle = self.types[type_id]
            if type_id in AFTER_EXTENSION:
                continue
            if special and type_id in special.courses:
                if not self.manager.dry_run:
                    special.plan_for_station(type_id, b)
                    self._equipped(entry)
                continue
            if free[b["id"]] < vehicle["staff"]["max"] or not self.manager._can_spend(vehicle["credits"]):
                continue
            link = buy_link(self.api.get_html(f"/buildings/{b['id']}/vehicles/new"), type_id)
            if link and self.manager._act("purchase", f"{vehicle['caption']} gekauft für neue Wache {b['caption']}", link,
                                          method="GET", cost=vehicle["credits"], building=b["id"], vehicle_type=type_id):
                if not self.manager.dry_run:
                    self._equipped(entry)

    def _equipped(self, entry):
        entry["equipped"] = True
        self.path.write_text(json.dumps(self.builds, ensure_ascii=False), encoding="utf-8")

    def hire_for_new(self):
        """Starts hiring (3 days, free) at the bot's stations until they have a basic staff."""
        ours = {e["station"]: e for e in self.builds if "station" in e}
        if not ours:
            return
        for b in self.api.buildings():  # read again: just built stations and hirings must be in it
            entry = ours.get(b["caption"])
            if not entry or b.get("hiring_phase") or b.get("hiring_automatic"):
                continue
            target = max(START_PEOPLE, 2 * self.types[entry["first_vehicle"]]["staff"]["max"])
            people = b.get("personal_count", 0)
            if people < target:
                self.manager._act("hire", f"Personalwerbung (3 Tage) für neue Wache {b['caption']}: {people} von {target} Personen",
                                  f"/buildings/{b['id']}/hire_do/3", method="GET", building=b["id"], gap=target - people)

    def switch_ready(self, buildings, vehicles):
        """
        Switches each station of the bot to ready once, as soon as it can send a vehicle. The link toggles, so stations that
        are ready are only remembered: one the player switches off later stays off.
        """
        done = {e["ready_id"] for e in self.builds if "ready_id" in e}
        crews = {}
        for v in vehicles:
            crew = self.types.get(v["vehicle_type"], {}).get("staff", {}).get("min") or 1
            crews[v["building_id"]] = min(crew, crews.get(v["building_id"], crew))
        for b in buildings:
            if (b["id"] in done or not (b.get("caption") or "").endswith("(Bot)") or "enabled" not in b
                    or b["id"] not in crews or b.get("personal_count", 0) < crews[b["id"]]):
                continue
            if b["enabled"] or self.manager._act("info", f"{b['caption']} ist jetzt einsatzbereit", f"/buildings/{b['id']}/active",
                                                 method="GET", building=b["id"]):
                self._remember(ready_id=b["id"])

    def run(self, no_slot, buildings, vehicles, special=None, hold=False, build=None):
        """All building steps of one run; an error in one step does not stop the others.
        hold: nothing new; build: how to build normal stations; both see first_stations.py
        """
        for number, action in enumerate((lambda: hold or self.extend_for(no_slot, buildings), lambda: self.equip(buildings, vehicles, special),
                     lambda: hold or self.build_special(buildings),
                     lambda: hold or (build or self.build_stations)(self.api.buildings()), self.hire_for_new,
                     lambda: self.switch_ready(buildings, vehicles))):
            with step(f"Wachenausbau {number}", "Wachenausbau"):
                action()
