"""
The start of a small account. The rules for a large one do not fit it: a station costs more than it earns in a day,
so it has to save up, and extensions for rare vehicles or special stations are of no use to one or two stations.

Below FIRST_STATIONS only the basics are bought: vehicles its own missions lack, a vehicle for every free slot, cheap
levels, then fire, police and rescue stations. Below SAVING_STATIONS the normal rules apply, but it still
spends what it saved (everything above the reserve) and buys for its own missions only.
"""
from . import activity, area_map, build_zone, placement
from .error_status import step
from .fleet import crew_needed, unserved_demand
from .station_builder import KINDS, MAX_STATIONS_PER_DAY, StationBuilder, building_price
from .station_upgrades import StationUpgrades
from .vehicle_buyer import VehicleBuyer, buy_link, free_personnel

FIRST_STATIONS = 10
SAVING_STATIONS = 50
# schools, hospital, control room, staging area: no missions come from them
NO_STATION = {1, 3, 4, 7, 8, 10, 14, 16, 27}
MAX_LEVEL_PRICE = 50_000  # above that a new station brings more
NEAR_GAP_KM = 2.5  # the first stations stay close together, but not in the same place
SHARE = {0: 5, 2: 3, 6: 2}  # building type -> how many of ten stations are to be of this kind
# what a station gets one after the other: HLF 20, ELW 1, DLK 23 / RTW / FuStW
VEHICLES = {0: (30, 3, 2), 18: (30, 3, 2), 2: (28,), 20: (28,), 6: (32,), 19: (32,)}


def count(buildings):
    return sum(1 for b in buildings if b["building_type"] not in NO_STATION)


class FirstStations:
    """One expansion run of a small account."""
    def __init__(self, manager):
        """manager: TrainingManager (api, credits, budget, dry_run, _can_spend, _act, hire)."""
        self.manager, self.api, self.types = manager, manager.api, manager.vehicle_types
        self.builder = StationBuilder(manager, self.types)

    def _next_vehicle(self, station, vehicles):
        """Type the station gets next, None for kinds that are not filled up."""
        kinds = VEHICLES.get(station["building_type"])
        return kinds and kinds[sum(v["building_id"] == station["id"] for v in vehicles) % len(kinds)]

    def _free_slots(self, station, vehicles):
        return (station.get("level") or 0) + 1 - sum(v["building_id"] == station["id"] for v in vehicles)

    def fill(self, buildings, vehicles):
        """One vehicle for every station with a free slot and the people for it."""
        free = free_personnel(buildings, vehicles, self.types)
        for b in buildings:
            type_id = self._next_vehicle(b, vehicles)
            if not type_id or type_id not in self.types or self._free_slots(b, vehicles) <= 0:
                continue
            vehicle = self.types[type_id]
            if free[b["id"]] < vehicle["staff"]["max"] or not self.manager._can_spend(vehicle["credits"]):
                continue
            link = buy_link(self.api.get_html(f"/buildings/{b['id']}/vehicles/new"), type_id)
            if link:
                self.manager._act("purchase", f"{vehicle['caption']} gekauft für {b['caption']} (freier Stellplatz)", link,
                                  method="GET", cost=vehicle["credits"], building=b["id"], vehicle_type=type_id)

    def hire(self, buildings, vehicles):
        """Hires (3 days, free) where the next vehicle would have no crew."""
        self.manager.hire([b for b in buildings if b["building_type"] not in VEHICLES], vehicles)
        for b in buildings:
            type_id = self._next_vehicle(b, vehicles)
            if type_id not in self.types or b.get("hiring_phase") or b.get("hiring_automatic"):
                continue
            need = crew_needed([v for v in vehicles if v["building_id"] == b["id"]], self.types) + self.types[type_id]["staff"]["max"]
            people = b.get("personal_count", 0)
            if people < need:
                self.manager._act("hire", f"Personalwerbung (3 Tage) in {b['caption']}: {people} von {need} Personen",
                                  f"/buildings/{b['id']}/hire_do/3", method="GET", building=b["id"], gap=need - people)

    def _site(self, buildings, building_type, same_kind, gap):
        """The real station closest to the own ones; if there is none left, wherever the normal rules would build."""
        site = self.builder._site(buildings, building_type, same_kind, gap, placement.SAME_PLACE_KM)
        core, area = placement.core_area(buildings), placement.main_area(buildings)
        own = [b for b in buildings if b["building_type"] in same_kind]
        near = [(placement._km(core[0], core[1], s["lat"], s["lng"]), s) for s in self.builder.real_stations or []
                if s["type"] == building_type and area.contains(s["lat"], s["lng"])
                and placement._nearest(s["lat"], s["lng"], own) >= NEAR_GAP_KM] if core else []
        if not near:
            return site
        distance, s = min(near, key=lambda n: n[0])
        return s["lat"], s["lng"], distance, s["name"]

    def _choices(self, buildings, form):
        """[(rank, kind, site, price)] of the stations that could be built, the one that helps most for its price first."""
        result = []
        for kind in KINDS:
            building_type, same_kind, _, gap, first_vehicle = kind
            price = building_price(form, building_type)
            site = price and self._site(buildings, building_type, same_kind, gap)
            if site:
                own = sum(b["building_type"] in same_kind for b in buildings)
                result.append(((own + 1) * price / SHARE[building_type], kind, site, price))
        return sorted(result, key=lambda c: c[0])

    def build(self, buildings):
        """Builds the next stations; if the best one is still too expensive, the account saves up for it."""
        known = list(buildings)
        while count(known) < FIRST_STATIONS and self.builder._built_today() < MAX_STATIONS_PER_DAY:
            choices = self._choices(known, self.api.get_html("/buildings/new"))
            if not choices:
                if self.builder.real_stations is not None:
                    build_zone.grow()  # the next run builds further out
                return
            _, (building_type, _, label, _, first_vehicle), site, price = choices[0]
            total = price + (self.types[first_vehicle]["credits"] if building_type else 0)  # a fire station brings its first one
            if not self.manager._can_spend(total):
                needed = f"{total + self.manager.reserve:,}".replace(",", ".")
                activity.log("info", f"Spart auf die nächste Wache: {label}, gebaut wird ab {needed} Credits (mit Reserve)")
                return
            if not self.builder._build(building_type, label, first_vehicle, site, price, known) or self.manager.dry_run:
                return  # a plan costs nothing, so it would go on forever
            known.append({"id": None, "caption": self.builder.last_name, "building_type": building_type,
                          "latitude": site[0], "longitude": site[1]})

    def run(self, buildings, vehicles):
        """All steps of one run; an error in one step does not stop the others."""
        credits = f"{self.manager.credits:,}".replace(",", ".")
        activity.log("info", f"Aufbauphase: {count(buildings)} von {FIRST_STATIONS} Wachen, noch keine Sonderwachen und "
                             f"Spezialausbauten | Credits {credits}")
        activity.set_state(credits=self.manager.credits, training_demand={})
        upgrades = StationUpgrades(self.builder)
        upgrades.max_level_price = MAX_LEVEL_PRICE
        demand = unserved_demand(self.manager.shortages.demand(), vehicles)
        for number, action in enumerate((
                lambda: VehicleBuyer(self.manager, self.types).run(demand, buildings, vehicles),
                lambda: self.builder.equip(buildings, vehicles),
                lambda: self.fill(buildings, self.api.vehicles()),
                lambda: self.hire(buildings, self.api.vehicles()),
                lambda: upgrades.raise_level(buildings, vehicles),
                lambda: self.build(buildings),
                self.builder.hire_for_new,
                lambda: area_map.save(self.api.buildings()))):
            with step(f"Aufbauphase {number}", "Aufbauphase"):
                action()
        activity.set_state(credits=self.manager.credits)
