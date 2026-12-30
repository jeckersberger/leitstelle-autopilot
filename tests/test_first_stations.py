import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from missionchief import activity, balance, first_stations, station_builder, training_manager, vehicle_buyer
from missionchief.paths import VEHICLES_FILE

TYPES = {int(k): v for k, v in json.loads(VEHICLES_FILE.read_text(encoding="utf-8")).items()}
PRICES = {0: 100_000, 2: 200_000, 6: 100_000, 25: 100_000, 12: 100_000}
RW_RAIL = next(i for i, v in TYPES.items() if v["caption"] == "RW-Schiene")


class Game:
    """A small account: it remembers what is bought and built, like the real game."""
    def __init__(self, credits, stations=1):
        self.money, self.log = credits, []
        self.houses = [self.house(i, 0, f"FFW {i}", 49.38 + i * 0.05, 11.30) for i in range(stations)]
        self.cars = [{"id": 1, "building_id": 0, "vehicle_type": 30}]

    @staticmethod
    def house(number, kind, name, lat, lng, people=10):
        return {"id": number, "building_type": kind, "caption": name, "latitude": lat, "longitude": lng, "level": 0,
                "personal_count": people, "extensions": [], "enabled": True}

    def credits(self):
        return self.money

    def buildings(self):
        return [dict(b) for b in self.houses]

    def vehicles(self):
        return [dict(v) for v in self.cars]

    def get_html(self, path):
        if path == balance.DAY_PAGE:
            return f"<tr><td>0</td><td>0</td><td>20000</td><td>{time.strftime('%d.%m.%Y')}</td></tr>"
        if path == "/buildings/new":
            return "".join(f'<input value="Bauen {p:,} Credits" id="build_credits_{k}">'.replace(",", ".") for k, p in PRICES.items())
        if path.endswith("/vehicles/new"):
            number = int(path.split("/")[2])
            return str(number) if sum(v["building_id"] == number for v in self.cars) <= self.houses[number]["level"] else ""
        return ""

    def post(self, path, fields=None):
        values = dict(fields or {})
        kind = int(values["building[building_type]"])
        self.houses.append(self.house(len(self.houses), kind, values["building[name]"], float(values["building[latitude]"]),
                                      float(values["building[longitude]"])))
        self.money -= PRICES[kind]
        self.log.append(kind)
        return True, {"status": 200}

    def request(self, path, method="GET", fields=None):
        if path.startswith("buy/"):
            _, number, kind = path.split("/")
            self.cars.append({"id": len(self.cars) + 1, "building_id": int(number), "vehicle_type": int(kind)})
            self.money -= TYPES[int(kind)]["credits"]
        self.log.append(path)
        return {"status": 200, "text": ""}


class FirstStationsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        folder = Path(folder.name)
        link = lambda page, kind: f"buy/{page}/{kind}" if page else None
        for patcher in (mock.patch.object(station_builder, "BUILDS_FILE", folder / "builds.json"),
                        mock.patch.object(vehicle_buyer, "PURCHASES_FILE", folder / "purchases.json"),
                        mock.patch.object(vehicle_buyer, "CREW_CHECK_DELAY", 0),
                        mock.patch.object(training_manager, "LAST_RUN_FILE", str(folder / "last.json")),
                        mock.patch.object(training_manager, "PENDING_FILE", str(folder / "pending.json")),
                        mock.patch.object(station_builder.real_stations, "load", return_value=[]),
                        mock.patch.object(training_manager.build_zone, "fix_core"), mock.patch.object(first_stations.build_zone, "grow"),
                        mock.patch.object(first_stations.area_map, "save"), mock.patch.object(training_manager.area_map, "save"),
                        *(mock.patch.object(module, "buy_link", link) for module in (first_stations, vehicle_buyer, station_builder)),
                        mock.patch.object(activity, "set_state"), mock.patch.object(activity, "log")):
            started = patcher.start()
            self.addCleanup(patcher.stop)
        self.messages = started

    def run_bot(self, game, dry_run=False):
        shortages = mock.Mock(**{"demand.return_value": {}})
        alliance = mock.Mock(**{"demand.return_value": {"RW-Schiene": ([RW_RAIL], 3)}})
        manager = training_manager.TrainingManager(game, shortages, reserve=50_000, dry_run=dry_run, vehicle_types=TYPES,
                                                   alliance_needs=alliance)
        manager.run()
        return manager

    def logged(self):
        return [(c.args[0], c.args[1]) for c in self.messages.call_args_list]

    def test_builds_from_its_savings_but_keeps_the_reserve(self):
        game = Game(180_000)
        self.run_bot(game)
        self.assertEqual([k for k in game.log if isinstance(k, int)], [0])  # 100,000 although only 20,000 came in today
        self.assertGreaterEqual(game.money, 50_000)
        self.assertFalse([m for kind, m in self.logged() if kind == "error"])

    def test_saves_up_instead_of_buying_what_the_alliance_lacks(self):
        game = Game(120_000)
        self.run_bot(game)
        self.assertEqual([k for k in game.log if isinstance(k, int) or "extension" in k or "buy" in k], [])
        self.assertTrue(any("Spart auf die nächste Wache" in m for _, m in self.logged()))

    def test_grows_to_a_mix_of_basic_stations(self):
        game = Game(5_000_000)
        for _ in range(3):
            self.run_bot(game)
            if first_stations.count(game.houses) >= first_stations.FIRST_STATIONS:
                break
        kinds = [b["building_type"] for b in game.houses]
        self.assertEqual(len(kinds), first_stations.FIRST_STATIONS)
        self.assertEqual((kinds.count(0), kinds.count(2), kinds.count(6)), (6, 2, 2))
        self.assertNotIn(25, kinds)

    def test_first_stations_stay_close(self):
        def real(name, north):
            return {"type": 0, "lat": 49.38 + north, "lng": 11.30, "name": name}

        station_builder.real_stations.load.return_value = [real("Weit", 0.06), real("Nah", 0.03), real("Daneben", 0.01)]
        game = Game(160_000)
        self.run_bot(game)
        self.assertEqual(game.houses[-1]["caption"], "Nah (Bot)")  # 3.3 km; the other ones are 6.7 and 1.1 km away

    def test_hires_for_the_next_vehicle_and_fills_free_slots(self):
        game = Game(100_000)
        game.houses[0]["level"] = 1  # room for a second vehicle: ELW 1, three people
        self.run_bot(game)
        self.assertIn("/buildings/0/hire_do/3", game.log)  # 9 of 10 people sit in the first one
        self.assertNotIn("buy/0/3", game.log)
        game.houses[0]["personal_count"] = 12
        self.run_bot(game)
        self.assertIn("buy/0/3", game.log)

    def test_plan_only_spends_nothing(self):
        game = Game(5_000_000)
        self.run_bot(game, dry_run=True)
        self.assertEqual((game.log, game.money), ([], 5_000_000))
        self.assertEqual(sum("Neue Wache" in m for _, m in self.logged()), 1)

    def test_more_stations_follow_the_normal_rules_and_large_ones_the_daily_limit(self):
        for stations, own_only, budget in ((10, True, 250_000), (50, False, 18_000)):
            game = Game(300_000, stations)
            with mock.patch.object(first_stations.FirstStations, "run") as first, \
                    mock.patch.object(training_manager, "StationBuilder"), mock.patch.object(training_manager, "VehicleBuyer"), \
                    mock.patch.object(training_manager, "SpecialVehicles") as special, mock.patch.object(training_manager, "StationUpgrades"), \
                    mock.patch.object(training_manager, "HospitalUpgrades"), mock.patch.object(training_manager, "ClassroomFill"):
                special.return_value.virtual_vehicles.return_value = []
                training_manager.StationBuilder.return_value.extension_vehicles.return_value = []
                manager = self.run_bot(game)
            first.assert_not_called()
            self.assertEqual((manager.own_only, manager.budget), (own_only, budget))
            self.assertEqual("RW-Schiene" in manager.purchase_demand([]), not own_only)


if __name__ == "__main__":
    unittest.main()
