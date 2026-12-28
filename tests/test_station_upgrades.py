import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import station_upgrades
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
        kinds = mock.patch.object(station_upgrades, "EXTENSIONS", KINDS)
        kinds.start()
        self.addCleanup(kinds.stop)
        self.manager = mock.Mock(dry_run=False)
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

    def test_no_second_one_nearby_none_without_crew_or_while_building(self):
        has = {**station(1, 0, 50), "extensions": [{"caption": "Tierrettung", "available": True}]}
        building = {**station(2, 12, 50), "extensions": [{"caption": "Sanitätsdienst", "available": False}]}
        self.upgrades().extend([has, station(3, 0, 50, lat=49.02), building, station(4, 12, 1)], [])
        self.manager._act.assert_not_called()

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
        self.assertFalse(self.upgrades().raise_level([empty, dear], [{"building_id": 3}] * 2))
        self.assertTrue(self.upgrades().raise_level([empty, full], [{"building_id": 2}]))
        self.assertEqual(self.manager._act.call_args.kwargs["building"], 2)

    def test_trial_run_remembers_nothing(self):
        self.manager.dry_run = True
        upgrades = self.upgrades()
        upgrades.extend([station(20, 12, 50)], [])
        self.assertFalse(upgrades.builder.path.exists())


if __name__ == "__main__":
    unittest.main()
