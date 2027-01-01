"""
The start of a small account. The rules for a large one do not fit it: a station costs more than it earns in a day,
so it has to save up, and extensions for rare vehicles or special stations are of no use to one or two stations.

Existing stations come first: the vehicles missions of this size ask for (station_needs.py), a level where a parking space
is missing for one, people for them. Only then does it build. Below FIRST_STATIONS that is all it does, with fire, police
and rescue stations only. Below SAVING_STATIONS the normal rules follow, but it still spends what it saved (everything above
the reserve) and buys for its own missions only.
"""
from . import activity, area_map, build_zone, building_share, placement, station_needs
from .error_status import step
from .first_needs import FirstNeeds
from .fleet import crew_needed, unserved_demand
from .station_builder import KINDS, MAX_STATIONS_PER_DAY, StationBuilder, building_price
from .staff import in_class
from .station_upgrades import level_offer
from .vehicle_buyer import VehicleBuyer, buy_link, free_personnel

FIRST_STATIONS = 10
SAVING_STATIONS = 50
# schools, hospital, control room, staging area: no missions come from them
NO_STATION = {1, 3, 4, 7, 8, 10, 14, 16, 27}
MAX_LEVEL_PRICE = 60_000  # the first two levels; the third costs 160,000, a new station brings more
FEW_STATIONS = 3  # below that a new station helps more than waiting for people
ENOUGH = 0.75  # of the needed vehicles; hiring takes days, so the last ones do not stop the building
NEAR_GAP_KM = 2.5  # the first stations stay close together, but not in the same place
SHARE = {0: 5, 2: 3, 6: 2}  # building type -> how many of ten stations are to be of this kind


def count(buildings):
    return sum(1 for b in buildings if b["building_type"] not in NO_STATION)


class FirstStations:
    """One expansion run of a small account."""
    def __init__(self, manager):
        """manager: TrainingManager (api, credits, budget, dry_run, _can_spend, _act, hire)."""
        self.manager, self.api, self.types = manager, manager.api, manager.vehicle_types
        self.builder = StationBuilder(manager, self.types)
        self.hold = False

    def fill(self, buildings, vehicles, limit=None):
        """
        One vehicle for every station with a free slot and the people for it: first what missions of this size need.
        limit: for large accounts, that many stations per run and no saving up for it.
        """
        free = free_personnel(buildings, vehicles, self.types)
        plan, _ = station_needs.assign(buildings, vehicles, self.types)
        ready = [b for b in buildings if b["id"] in plan and free[b["id"]] >= self.types[plan[b["id"]]]["staff"]["max"]]
        if limit:  # the emptiest stations first
            ready.sort(key=lambda b: sum(v["building_id"] == b["id"] for v in vehicles))
        for b in ready[:limit]:
            type_id = plan[b["id"]]
            vehicle = self.types[type_id]
            if limit and not self.manager._can_spend(vehicle["credits"]):
                return
            if not self.manager._can_spend(vehicle["credits"]):
                self._saving(f"{vehicle['caption']} für {b['caption']}", vehicle["credits"])
                continue
            link = buy_link(self.api.get_html(f"/buildings/{b['id']}/vehicles/new"), type_id)
            if link and free[b["id"]] - in_class(self.api, b["id"]) >= vehicle["staff"]["max"]:
                self.manager._act("purchase", f"{vehicle['caption']} gekauft für {b['caption']} (freier Stellplatz)", link,
                                  method="GET", cost=vehicle["credits"], building=b["id"], vehicle_type=type_id)

    def raise_levels(self, buildings, vehicles):
        """A parking space for every needed vehicle that has none; the station with the lowest level first."""
        _, no_space = station_needs.assign(buildings, vehicles, self.types)
        for group in dict.fromkeys(g for g, _ in no_space):
            wanted = sum(g == group for g, _ in no_space)
            for b in sorted((b for b in buildings if b["building_type"] in group and b.get("enabled", True)),
                            key=lambda b: b.get("level") or 0):
                if not wanted:
                    break
                level = b.get("level") or 0
                offer = level_offer(self.api.get_html(f"/buildings/{b['id']}/expand"), level)
                if not offer or offer[1] > MAX_LEVEL_PRICE:
                    continue
                if not self.manager._can_spend(offer[1]):
                    self._saving(f"Ausbau von {b['caption']}", offer[1])
                    break
                if self.manager._act("extension", f"{b['caption']} auf Stufe {level + 1} ausgebaut (Platz für fehlende Fahrzeuge)",
                                     offer[0], method="GET", cost=offer[1], building=b["id"]):
                    wanted -= 1

    def _saving(self, what, price):
        if self.hold:
            return  # one message per run is enough
        self.hold = True
        needed = f"{price + self.manager.reserve:,}".replace(",", ".")
        activity.log("info", f"Spart, bevor neu gebaut wird: {what}, ab {needed} Credits (mit Reserve)")

    def hire(self, buildings, vehicles):
        """Hires (3 days, free) where the next vehicle would have no crew. Returns the stations that hire for one."""
        plan, _ = station_needs.assign(buildings, vehicles, self.types)
        hiring = set()
        for b in buildings:
            type_id = plan.get(b["id"])
            if type_id is None or b.get("hiring_phase") or b.get("hiring_automatic"):
                continue
            need = crew_needed([v for v in vehicles if v["building_id"] == b["id"]], self.types) + self.types[type_id]["staff"]["max"]
            people = b.get("personal_count", 0)
            if people < need:
                hiring.add(b["id"])
                self.manager._act("hire", f"Personalwerbung (3 Tage) in {b['caption']}: {people} von {need} Personen",
                                  f"/buildings/{b['id']}/hire_do/3", method="GET", building=b["id"], gap=need - people)
        return hiring

    def complete(self, buildings, vehicles):
        """
        Vehicles and parking spaces the missions of the present size need. Afterwards `hold` says whether new stations
        and extensions have to wait: the money goes into this first, or too many vehicles still wait for their crew.
        """
        self.hold = False
        with step("Vorhandene Wachen füllen", "Aufbauphase"):
            self.fill(buildings, vehicles)
        with step("Stellplätze für fehlende Fahrzeuge", "Aufbauphase"):
            self.raise_levels(buildings, vehicles)
        buildings, vehicles = self.api.buildings(), self.api.vehicles() + [v for v in vehicles if v.get("planned")]
        with step("Zelle, Krankenhaus und Schule nach Bedarf", "Aufbauphase"):
            if not self.hold:
                needs = FirstNeeds(self.manager, self.builder)
                needs.run(buildings, vehicles)
                if needs.saving:
                    self._saving(*needs.saving)
        hiring = set()
        with step("Personal für fehlende Fahrzeuge", "Aufbauphase"):
            hiring = self.hire(buildings, vehicles)
        share = station_needs.coverage(buildings, vehicles)
        if not self.hold and count(buildings) >= FEW_STATIONS and share < ENOUGH:
            self.hold = True
            activity.log("info", f"Erst auffüllen, dann neu bauen: {share:.0%} der Fahrzeuge vorhanden, die Einsätze bei "
                                 f"{count(buildings)} Wachen verlangen")
        return hiring

    def _site(self, buildings, building_type, same_kind):
        """The real station closest to the own ones; if there is none left, the one the normal rules would take."""
        site = self.builder._site(buildings, building_type, same_kind, placement.SAME_PLACE_KM)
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
            building_type, same_kind, _, _ = kind
            price = building_price(form, building_type)
            site = price and self._site(buildings, building_type, same_kind)
            if site:
                own = sum(b["building_type"] in same_kind for b in buildings)
                result.append(((own + 1) * price / SHARE[building_type], kind, site, price))
        return sorted(result, key=lambda c: c[0])

    def build(self, buildings, limit=FIRST_STATIONS):
        """Builds the next stations; if the best one is still too expensive, the account saves up for it."""
        known = list(buildings)
        while count(known) < limit and self.builder._built_today() < MAX_STATIONS_PER_DAY:
            choices = self._choices(known, self.api.get_html("/buildings/new"))
            if not choices:
                if self.builder.real_stations is not None:
                    build_zone.grow()  # the next run builds further out
                return
            _, (building_type, _, label, first_vehicle), site, price = choices[0]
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
        demand = unserved_demand(self.manager.shortages.demand(), vehicles)
        for number, action in enumerate((
                lambda: VehicleBuyer(self.manager, self.types).run(demand, buildings, vehicles),
                lambda: self.builder.equip(buildings, vehicles),
                lambda: self.complete(buildings, self.api.vehicles()),
                lambda: self.manager.hire([b for b in buildings if not station_needs.is_basic(b)], vehicles),
                lambda: self.hold or self.build(buildings),
                self.builder.hire_for_new,
                lambda: building_share.share(self.builder, self.api.buildings()),
                lambda: area_map.save(self.api.buildings()))):
            with step(f"Aufbauphase {number}", "Aufbauphase"):
                action()
        activity.set_state(credits=self.manager.credits)
