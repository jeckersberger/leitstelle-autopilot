import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import station_builder, station_needs
from missionchief.station_builder import StationBuilder, building_price, extensions_for
from tests.test_vehicle_buyer import station

FORM = ('<input type="submit" name="commit" value="Bauen 1.456.272 Credits" id="build_credits_0" class="btn" />'
        '<input type="submit" name="commit" value="Bauen 30 Coins" class="btn" />'
        '<input type="submit" name="commit" value="Bauen 200.000 Credits" id="build_credits_2" class="btn" />')


def extension_row(name, vehicles, index, css="btn btn-success "):
    return (f'<tr> <td> <b>{name}</b> <div class="allowed-vehicle-types"> Fahrzeuge: {vehicles} </div> </td> <td> 7 Tage </td>'
            f'<td><a class="{css}" rel="nofollow" data-method="post" href="/buildings/1/extension/credits/{index}?redirect_building_id=1">'
            f'200.000 Credits</a> <a class="btn" href="/buildings/1/extension/coins/{index}">25 Coins</a></td> </tr>')


PAGE = extension_row("Fachgruppe Schwere Bergung", "MzGW SB", 9) + \
    extension_row("2. Technischer Zug", "MzGW (FGr N) und NEA50", 5, "btn btn-success disabled")
TYPES = {109: {"caption": "MzGW SB", "credits": 15000, "possibleBuildings": [9], "staff": {"max": 9}},
         110: {"caption": "NEA50", "credits": 10000, "possibleBuildings": [9], "staff": {"max": 0}},
         28: {"caption": "RTW", "credits": 5000, "possibleBuildings": [2], "staff": {"max": 2}}}


# real stations of every kind, about 5 km apart
REAL = [{"type": kind, "name": f"Echt {kind} {i} {j}", "lat": 49.0 + i * 0.045, "lng": 11.0 + j * 0.07}
             for kind in range(32) for i in range(-3, 4) for j in range(-3, 4)]


class ParseTest(unittest.TestCase):
    def test_prices(self):
        self.assertEqual(building_price(FORM, 0), 1456272)
        self.assertEqual(building_price(FORM, 2), 200000)
        self.assertIsNone(building_price(FORM, 6))

    def test_extension_with_the_wanted_slot_credits_only(self):
        offer, = extensions_for(PAGE, "MzGW SB")
        self.assertEqual((offer["price"], offer["days"], offer["name"]), (200000, 7, "Fachgruppe Schwere Bergung"))
        self.assertEqual(offer["link"], "/buildings/1/extension/credits/9?redirect_building_id=1")
        self.assertEqual(extensions_for(PAGE, "NEA50"), [])  # button disabled


class BuilderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(station_builder.real_stations, "load", return_value=REAL)
        self.real = patcher.start()
        any_size = mock.patch.multiple(station_needs, LATE=0, EXTENSION_FROM={}, SPECIAL_FROM={})  # these towns are tiny
        any_size.start()
        self.addCleanup(any_size.stop)
        zone = mock.patch.object(station_builder.build_zone, "grow")
        zone.start()
        self.addCleanup(zone.stop)
        self.addCleanup(patcher.stop)
        small = mock.patch.object(station_builder, "SMALL", 0)
        small.start()
        self.addCleanup(small.stop)
        self.manager = mock.Mock(dry_run=False, own_only=False)
        self.manager._can_spend.return_value = True
        self.manager._act.return_value = True
        self.manager.api.get_html.side_effect = lambda path: FORM if path == "/buildings/new" else PAGE

    def builder(self):
        return StationBuilder(self.manager, TYPES, path=Path(self.tmp.name) / "builds.json")

    def town(self):  # dense centre of other buildings, no rescue station
        return [station(i, 4, 0, lat=49.0 + (i % 4) * 0.01, lng=11.0 + (i // 4) * 0.015) for i in range(16)]

    def test_extension_is_bought_once(self):
        thw = [station(1, 9, 50), station(2, 9, 50)]
        self.builder().extend_for([109, 109], thw)
        self.builder().extend_for([109], thw)  # still being built
        self.manager._act.assert_called_once()

    def test_types_that_need_the_same_extension_share_it(self):
        offer = {"name": "Technik und Sicherheit", "price": 100000, "days": 7, "link": "/x"}
        thw = [station(1, 9, 50), station(2, 9, 50)]
        types = {**TYPES, 110: TYPES[109]}
        with mock.patch.object(station_builder, "extensions_for", return_value=[offer]):
            builder = StationBuilder(self.manager, types, path=Path(self.tmp.name) / "builds.json")
            builder.extend_for([109, 110], thw)
        self.manager._act.assert_called_once()
        planned = builder.extension_vehicles([])
        self.assertEqual([p["vehicle_type"] for p in planned], [109, 110])
        self.assertEqual(len({p["building_id"] for p in planned}), 1)

    def test_crew_for_a_running_extension_is_planned_until_the_vehicle_is_there(self):
        builder = self.builder()
        builder.extend_for([109], [station(1, 9, 50)])
        self.assertEqual(builder.extension_vehicles([]), [{"building_id": 1, "vehicle_type": 109, "planned": True}])
        self.assertEqual(builder.extension_vehicles([{"building_id": 1, "vehicle_type": 109}]), [])

    def test_extension_not_far_away(self):
        self.builder().extend_for([109], self.town() + [station(99, 9, 50, lat=49.4)])
        self.manager._act.assert_not_called()

    def test_gap_is_filled_near_the_town_and_limited_per_day(self):
        with mock.patch.object(station_builder, "KINDS", station_builder.KINDS[:1]), \
                mock.patch.object(station_builder, "MAX_STATIONS_PER_DAY", 2):
            builder = self.builder()
            town = self.town()
            town[0]["leitstelle_building_id"] = 77  # most buildings have none
            builder.build_stations(town)
            self.builder().build_stations(self.town())
        self.assertEqual(self.manager._act.call_count, 2)
        fields = dict(self.manager._act.call_args_list[0].kwargs["fields"])
        self.assertEqual(fields["building[building_type]"], "2")
        self.assertEqual(fields["build_with_coins"], "")
        self.assertEqual(fields["building[leitstelle_building_id]"], "77")
        self.assertLess(abs(float(fields["building[latitude]"]) - 49.0), 0.12)
        self.assertEqual(self.manager._act.call_args_list[0].kwargs["cost"], 200000)

    def test_real_sites_and_names_come_first(self):
        self.real.return_value = [
            {"type": 2, "name": "Rettungswache Altdorf", "lat": 49.06, "lng": 11.02},
            {"type": 2, "name": "Rettungswache Altdorf", "lat": 49.0, "lng": 11.07},
            {"type": 2, "name": "Rettungswache Hamburg", "lat": 53.5, "lng": 10.0}]
        with mock.patch.object(station_builder, "KINDS", station_builder.KINDS[:1]), \
                mock.patch.object(station_builder, "MAX_STATIONS_PER_DAY", 5):
            built = self.builder().build_stations(self.town())
        self.assertEqual(built, 2)  # no computed site and nothing far away once the real ones exist
        fields = [dict(c.kwargs["fields"]) for c in self.manager._act.call_args_list]
        self.assertEqual({f["building[latitude]"] for f in fields}, {"49.060000", "49.000000"})
        self.assertEqual([f["building[name]"] for f in fields],
                         ["Rettungswache Altdorf (Bot)", "Rettungswache Altdorf 2 (Bot)"])

    def test_zone_grows_only_when_it_is_full(self):
        site = [{"type": 2, "name": "Rettungswache Altdorf", "lat": 49.0, "lng": 11.07}]
        self.real.return_value = site
        with mock.patch.object(station_builder, "KINDS", station_builder.KINDS[:1]), \
                mock.patch.object(station_builder.build_zone, "grow") as grow:
            with mock.patch.object(station_builder, "MAX_STATIONS_PER_DAY", 0):
                self.builder().build_stations(self.town())  # not today, but there is a site left
            self.builder().build_stations(self.town())  # builds it
            self.real.return_value = None
            self.builder().build_stations(self.town())  # sites unknown
            grow.assert_not_called()
            self.real.return_value = site
            self.builder().build_stations(self.town() + [station(90, 2, 0, lat=49.0, lng=11.07)])
            grow.assert_called_once()

    def test_without_a_free_real_station_it_goes_next_to_a_fitting_real_place(self):
        def spot(kind, north):
            return {"type": kind, "name": f"Echt {kind}", "lat": 49.0 + north, "lng": 11.0}
        self.real.return_value = [spot(6, 0.03), spot(6, 0.05), spot(4, 0.04), spot(0, 0.02), spot(17, 3), spot(21, 0.01)]
        builder, town = self.builder(), self.town()

        def distance(kind, gap, place, own=()):
            lat, lng, _, name = builder._site(town + list(own), kind, {kind}, gap / 2, gap)
            self.assertIsNone(name)
            return station_builder.placement._km(lat, lng, 49.0 + place, 11.0)
        for kind, gap, place in ((17, 20, 0.05), (5, 25, 0.04), (25, 12, 0.02), (9, 10, 0.02)):  # police, hospital, fire station
            self.assertAlmostEqual(distance(kind, gap, place), 0.2, places=1)  # although one of 17 exists far away
        self.assertEqual(builder._site(town, 21, {21}, 7, 15)[3], "Echt 21")  # its own real one comes first
        self.assertIsNone(builder._site(town + [station(90, 17, 0, lat=49.04, lng=11.0)], 17, {17}, 10, 20))  # too close

    def test_rather_the_next_village_than_next_door(self):
        far = mock.patch.object(station_builder.build_zone, "can_grow", return_value=False)  # the zone has its largest size
        far.start()
        self.addCleanup(far.stop)
        self.real.return_value = [{"type": 0, "name": "FF", "lat": 49.0 + north, "lng": 11.0} for north in (0.0, 0.05)]
        own = [station(1, 0, 0, lat=49.0, lng=11.0)]
        self.assertAlmostEqual(self.builder()._site(own, 6, {6, 19}, 0.5)[0], 49.05, places=2)
        self.real.return_value = self.real.return_value[:1]
        self.assertAlmostEqual(self.builder()._site(own, 6, {6, 19}, 0.5)[0], 49.0, places=2)  # nothing else there

    def test_normal_stations_wait_for_the_larger_zone(self):
        self.real.return_value = [{"type": 2, "name": "RW", "lat": 49.0, "lng": 11.0}, {"type": 0, "name": "FF", "lat": 49.06, "lng": 11.0}]
        built = [station(90, 2, 0, lat=49.0, lng=11.0)]
        self.assertIsNone(self.builder()._site(self.town() + built, 2, {2, 20}, 0.5))
        self.assertIsNone(self.builder()._site(self.town() + built, 6, {6, 19}, 0.5))
        self.assertIsNotNone(self.builder()._site(self.town() + built, 0, {0, 18}, 0.5))

    def test_waits_while_the_real_sites_are_not_known(self):
        self.real.return_value = None
        self.assertEqual(self.builder().build_stations(self.town()), 0)
        self.real.assert_called_once()

    def test_small_account_builds_no_special_station_and_nothing_on_hold(self):
        builder = self.builder()
        with mock.patch.object(station_needs, "LATE", 25):
            self.assertFalse(builder.build_special(self.town()))
        with mock.patch.object(builder, "build_special") as special, mock.patch.object(builder, "build_stations") as stations:
            builder.run([], self.town(), [], hold=True)
        special.assert_not_called()
        stations.assert_not_called()

    def test_kind_the_game_got_later_is_built_too(self):
        form = ('<option value="31">Drohnenstaffel</option><option value="32">Neue Schule</option>'
                '<input value="Bauen 300.000 Credits" id="build_credits_31"><input value="Bauen 1 Credits" id="build_credits_32">')
        types = {**TYPES, 200: {"caption": "GW-Drohne", "credits": 9000, "possibleBuildings": [31], "staff": {"max": 2}},
                 201: {"caption": "ELW Drohne", "credits": 100, "possibleBuildings": [31], "staff": {"max": 2, "training": {"x": {}}}}}
        self.assertEqual(station_builder.new_kinds(form, types), [(31, {31}, "Drohnenstaffel", 15.0, 200)])
        self.assertEqual(station_builder.new_kinds(FORM, types), [])
        self.manager.api.get_html.side_effect = lambda path: form
        builder = StationBuilder(self.manager, types, path=Path(self.tmp.name) / "builds.json")
        self.assertTrue(builder.build_special(self.town()))
        self.assertEqual(self.manager._act.call_args.kwargs["building_type"], 31)

    def test_nothing_below_the_reserve_or_in_trial_mode(self):
        self.manager._can_spend.return_value = False
        self.assertEqual(self.builder().build_stations(self.town()), 0)
        self.manager._can_spend.return_value = True
        self.manager.dry_run = True
        builder = self.builder()
        builder.build_stations(self.town())
        self.assertFalse(builder.path.exists())

    def test_new_station_gets_its_first_vehicle_once(self):
        builder = self.builder()
        builder._remember(station="Rettungswache 1 (Bot)", first_vehicle=28)
        new = {**station(50, 2, 3), "caption": "Rettungswache 1 (Bot)"}
        self.manager.api.get_html.side_effect = \
            lambda path: '<a href="/buildings/50/vehicle/50/28/credits?building=50" class="btn">x</a>'
        builder.equip([new, station(51, 2, 9)], [])
        self.builder().equip([new], [])
        self.manager._act.assert_called_once()

    def test_new_station_hires_right_after_it_was_built(self):
        self.real.return_value = [{"type": 2, "name": "Rettungswache 1", "lat": 49.0, "lng": 11.07}]
        with mock.patch.object(station_builder, "KINDS", station_builder.KINDS[:1]), \
                mock.patch.object(station_builder, "MAX_STATIONS_PER_DAY", 1), \
                mock.patch.object(station_builder, "SPECIAL_KINDS", []):
            builder = self.builder()
            new = {**station(50, 2, 3), "caption": "Rettungswache 1 (Bot)"}
            self.manager.api.buildings.side_effect = [self.town(), self.town() + [new, station(51, 2, 0)]]
            builder.run([], self.town(), [])
        hires = [c.args[2] for c in self.manager._act.call_args_list if c.args[0] == "hire"]
        self.assertEqual(hires, ["/buildings/50/hire_do/3"])

    def test_special_kinds_take_turns_and_share_the_daily_limit(self):
        self.manager.api.get_html.side_effect = lambda path: "".join(
            f'<input value="Bauen 100.000 Credits" id="build_credits_{k[0]}">' for k in station_builder.SPECIAL_KINDS)
        builder = self.builder()
        self.assertTrue(builder.build_special(self.town()))
        with mock.patch.object(station_builder, "MAX_SPECIAL_PER_DAY", 1):
            self.assertFalse(self.builder().build_special(self.town()))
        with mock.patch.object(station_builder, "MAX_STATIONS_PER_DAY", 1):
            self.assertFalse(self.builder().build_special(self.town()))
            self.assertEqual(self.builder().build_stations(self.town()), 0)
        self.assertTrue(builder.build_special(self.town()))
        self.assertEqual([c.kwargs["building_type"] for c in self.manager._act.call_args_list], [25, 12])
        self.assertEqual((builder._built_today(), builder._built_today(special=False)), (2, 0))

    def test_first_vehicle_with_a_course_is_planned_not_bought(self):
        builder = self.builder()
        builder._remember(station="Wasserrettung 4 (Bot)", first_vehicle=28)
        new, special = {**station(50, 15, 9), "caption": "Wasserrettung 4 (Bot)"}, mock.Mock(courses={28: "gw_wasserrettung"})
        builder.equip([new], [], special)
        self.builder().equip([new], [], special)
        special.plan_for_station.assert_called_once_with(28, new)
        self.manager._act.assert_not_called()

    def test_no_hiring_while_one_is_running_or_enough_people(self):
        builder = self.builder()
        builder._remember(station="Rettungswache 1 (Bot)", first_vehicle=28)
        new = {**station(50, 2, 3), "caption": "Rettungswache 1 (Bot)"}
        self.manager.api.buildings.return_value = [{**new, "hiring_phase": 3}, {**new, "personal_count": 10}]
        builder.hire_for_new()
        self.manager._act.assert_not_called()

    def test_station_is_switched_to_ready_once_when_it_can_send_a_vehicle(self):
        def house(i, name, people, enabled):
            return {**station(i, 21, people), "caption": name, "enabled": enabled}
        rows = [house(1, "Hunde (Bot)", 10, False), house(2, "Eigene Wache", 10, False), house(3, "Ohne Personal (Bot)", 0, False),
                house(4, "Ohne Fahrzeug (Bot)", 10, False), house(5, "Schon bereit (Bot)", 10, True)]
        cars = [{"building_id": i, "vehicle_type": 28} for i in (1, 2, 3, 5)]
        self.builder().switch_ready(rows, cars)
        self.manager._act.assert_called_once()
        self.assertEqual((self.manager._act.call_args.args[2], self.manager._act.call_args.kwargs["method"]), ("/buildings/1/active", "GET"))

        for row in rows:
            row["enabled"] = False  # the player switches them off: the bot leaves them alone, also much later
        later = station_builder.time.time() + 2 * station_builder.BUILD_MEMORY
        with mock.patch.object(station_builder.time, "time", return_value=later):
            self.builder().switch_ready(rows, cars)
        self.manager._act.assert_called_once()

    def test_failed_or_planned_switch_is_tried_again(self):
        rows = [{**station(1, 21, 10), "caption": "Hunde (Bot)", "enabled": False}]
        cars = [{"building_id": 1, "vehicle_type": 28}]
        self.manager._act.return_value = False
        self.builder().switch_ready(rows, cars)
        self.manager._act.return_value, self.manager.dry_run = True, True
        self.builder().switch_ready(rows, cars)
        self.manager.dry_run = False
        self.builder().switch_ready(rows, cars)
        self.builder().switch_ready(rows, cars)
        self.assertEqual(self.manager._act.call_count, 3)


if __name__ == "__main__":
    unittest.main()
