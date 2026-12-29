import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import station_builder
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
        patcher = mock.patch.object(station_builder.real_stations, "load", return_value=[])
        self.real = patcher.start()
        zone = mock.patch.object(station_builder.build_zone, "grow")
        zone.start()
        self.addCleanup(zone.stop)
        self.addCleanup(patcher.stop)
        self.manager = mock.Mock(dry_run=False)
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

    def test_waits_while_the_real_sites_are_not_known(self):
        self.real.return_value = None
        self.assertEqual(self.builder().build_stations(self.town()), 0)
        self.real.assert_called_once()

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


if __name__ == "__main__":
    unittest.main()
