import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import station_upgrades, station_needs
from missionchief.station_builder import DAY, StationBuilder
from missionchief.station_upgrades import StationUpgrades, extension_offer, level_offer
from tests.test_station_builder import extension_row
from tests.test_vehicle_buyer import station

LEVELS = ('<a class="btn btn-success" href="/buildings/1/expand_do/credits?level=0">Ausbauen (10.000 Credits)</a>'
          '<a class="btn btn-success" href="/buildings/1/expand_do/coins?level=0">Ausbauen (10 Coins)</a>'
          '<a class="btn btn-success" href="/buildings/1/expand_do/credits?level=1">Ausbauen (260.000 Credits)</a>')
PAGE = extension_row("Führung", "ELW 1 (SEG)", 0) + extension_row("Sanitätsdienst", "GW-San", 1, "btn disabled")
TYPES = {59: {"caption": "ELW 1 (SEG)", "credits": 5000, "staff": {"max": 2}},
         185: {"caption": "GW-Tierrettung", "credits": 15000, "staff": {"max": 6}}}
KINDS = [(12, "Führung", 0, 59), (0, "Tierrettung", 15, 185)]


def car(building, status=4, type_id=59):
    return {"building_id": building, "vehicle_type": type_id, "fms_real": status}


class OfferTest(unittest.TestCase):
    def test_extension_for_credits_by_name(self):
        self.assertEqual(extension_offer(PAGE, "Führung")["link"], "/buildings/1/extension/credits/0?redirect_building_id=1")
        self.assertIsNone(extension_offer(PAGE, "Sanitätsdienst"))  # button disabled

    def test_level_for_credits(self):
        self.assertEqual(level_offer(LEVELS, 0), ("/buildings/1/expand_do/credits?level=0", 10000))
        self.assertIsNone(level_offer(LEVELS, 5))


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        any_size = mock.patch.multiple(station_needs, LATE=0, EXTENSION_FROM={}, SPECIAL_FROM={})  # these towns are tiny
        any_size.start()
        self.addCleanup(any_size.stop)
        kinds = mock.patch.object(station_upgrades, "EXTENSIONS", KINDS)
        kinds.start()
        self.addCleanup(kinds.stop)
        self.manager = mock.Mock(dry_run=False, own_only=False)
        self.manager._can_spend.return_value = True
        self.manager._act.return_value = True
        self.manager.api.get_html.side_effect = lambda path: LEVELS if path.endswith("/expand") else \
            PAGE + extension_row("Tierrettung", "GW-Tierrettung", 9)

    def upgrades(self):
        return StationUpgrades(StationBuilder(self.manager, TYPES, path=Path(self.tmp.name) / "builds.json"))

    def names(self):
        return [c.args[1] for c in self.manager._act.call_args_list]

    def test_kinds_take_turns_and_stop_at_the_daily_limit(self):
        stations = [station(i, 12, 50, lat=49.0 + i / 100) for i in range(8)] + [station(20, 0, 50)]
        for _ in range(station_upgrades.MAX_EXTENSIONS_PER_DAY + 2):
            self.upgrades().extend(stations, [])
        self.assertEqual(self.manager._act.call_count, station_upgrades.MAX_EXTENSIONS_PER_DAY)
        self.assertIn("Führung", self.names()[0])
        self.assertIn("Tierrettung", self.names()[1])

    def test_small_account_waits_until_missions_need_it(self):
        with mock.patch.multiple(station_needs, LATE=25, EXTENSION_FROM={"Tierrettung": 2}):
            self.assertFalse(self.upgrades().extend([station(20, 0, 50)], []))
            self.assertTrue(self.upgrades().extend([station(20, 0, 50), station(21, 6, 0)], []))
        self.assertIn("Tierrettung", self.names()[0])

    def test_no_second_one_nearby_none_without_crew_or_while_building(self):
        has = {**station(1, 0, 50), "extensions": [{"caption": "Tierrettung", "available": True}]}
        building = {**station(2, 12, 50), "extensions": [{"caption": "Sanitätsdienst", "available": False}]}
        self.upgrades().extend([has, station(3, 0, 50, lat=49.02), building, station(4, 12, 1)], [])
        self.manager._act.assert_not_called()

    def test_winch_only_with_a_free_parking_space_also_for_a_new_station(self):
        types = {**TYPES, 157: {"caption": "RTH Winde", "credits": 400000, "staff": {"max": 2}}}
        self.manager.api.get_html.side_effect = lambda path: extension_row("Windenrettung", "RTH Winde", 0)
        full = {**station(1, 5, 4), "level": 0}
        new = {**station(2, 5, 4), "level": 0, "enabled": False, "caption": "Hubschrauber 2 (Bot)"}
        off = {**new, "id": 3, "caption": "Vom Spieler abgeschaltet"}
        with mock.patch.object(station_upgrades, "EXTENSIONS", [(5, "Windenrettung", 0, 157)]):
            upgrades = StationUpgrades(StationBuilder(self.manager, types, path=Path(self.tmp.name) / "builds.json"))
            self.assertFalse(upgrades.extend([full, off], [car(1, type_id=31)]))
            self.assertTrue(upgrades.extend([full, off, new], [car(1, type_id=31)]))
        self.assertEqual(self.manager._act.call_args.kwargs["building"], 2)

    def test_first_vehicle_when_finished_and_only_once(self):
        self.upgrades().extend([station(20, 0, 50)], [])
        self.manager._act.reset_mock()
        page = '<a href="/buildings/20/vehicle/20/185/credits?building=20" class="btn">x</a>'
        self.manager.api.get_html.side_effect = lambda path: page
        for available in (False, True, True):
            b = {**station(20, 0, 50), "extensions": [{"caption": "Tierrettung", "available": available}]}
            self.upgrades().outfit([b], [], mock.Mock(courses={}))
        self.manager._act.assert_called_once()

    def test_level_only_for_full_stations_and_while_cheap(self):
        empty, full, dear = {**station(1, 2, 9), "level": 0}, {**station(2, 2, 9), "level": 0}, {**station(3, 2, 9), "level": 1}
        self.assertFalse(self.upgrades().raise_level([empty, dear], [car(3), car(3)]))
        self.assertTrue(self.upgrades().raise_level([empty, full], [car(2)]))
        self.assertEqual(self.manager._act.call_args.kwargs["building"], 2)

    def test_no_level_while_the_kind_stands_idle_or_without_people(self):
        full, no_people = {**station(2, 2, 9), "level": 0}, {**station(4, 2, 2), "level": 0}
        self.assertFalse(self.upgrades().raise_level([full], [car(2, 2), car(9, 2)]))
        self.assertFalse(self.upgrades().raise_level([no_people], [car(4)]))

    def bought_level(self, type_id=59):
        """A station whose second parking space was bought, with one vehicle; the game offers another one."""
        upgrades = self.upgrades()
        upgrades.builder._remember(level=1, building=2)
        page = f'<a href="/buildings/2/vehicle/2/{type_id}/credits?building=2" class="btn">x</a>'
        self.manager.api.get_html.side_effect = lambda path: page
        return upgrades, {**station(2, 2, 9), "level": 1}

    def test_bought_level_gets_its_vehicle_once_even_if_others_are_idle(self):
        upgrades, b = self.bought_level()
        for _ in range(2):
            upgrades.fill_levels([b], [car(2, 2)], mock.Mock(courses={}, **{"virtual_vehicles.return_value": []}))
        self.manager._act.assert_called_once()
        self.assertIn("neuer Stellplatz", self.names()[0])

    def test_bought_level_trains_the_crew_first(self):
        upgrades, b = self.bought_level()
        special = mock.Mock(courses={59: "course"}, **{"virtual_vehicles.return_value": []})
        upgrades.fill_levels([b], [car(2, 2)], special)
        special.plan_for_station.assert_called_once_with(59, b)
        self.manager._act.assert_not_called()

    def test_level_filled_by_something_else_is_left_alone(self):
        upgrades, b = self.bought_level()
        upgrades.fill_levels([b], [car(2), car(2)], None)
        self.manager._act.assert_not_called()

    def test_trial_run_remembers_nothing(self):
        self.manager.dry_run = True
        upgrades = self.upgrades()
        upgrades.extend([station(20, 12, 50)], [])
        self.assertFalse(upgrades.builder.path.exists())


if __name__ == "__main__":
    unittest.main()
