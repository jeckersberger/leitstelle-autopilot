import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import hospital_upgrades
from missionchief.hospital_upgrades import DEPARTMENTS, LARGE, HospitalUpgrades, is_full, next_department
from missionchief.station_builder import StationBuilder
from tests.test_station_builder import extension_row
from tests.test_vehicle_buyer import station

LEVEL = '<a class="btn" href="/buildings/1/expand_do/credits?level=5">Ausbauen (19.000 Credits)</a>'


def hospital(bid, patients=0, level=20, names=tuple(DEPARTMENTS), building=(), lat=49.0):
    return {**station(bid, 4, 0, lat=lat), "level": level, "patient_count": patients,
            "extensions": [{"caption": n, "available": n not in building} for n in (*names, *building)]}


class RulesTest(unittest.TestCase):
    def test_full_with_and_without_large_extension(self):
        self.assertTrue(is_full(hospital(1, 30)))
        self.assertFalse(is_full(hospital(1, 30, names=(LARGE,))))
        self.assertTrue(is_full(hospital(1, 30, building=(LARGE,))))  # not usable yet

    def test_basic_departments_first_and_only_with_what_they_need(self):
        self.assertEqual(next_department(hospital(1, names=())), "Allgemeine Innere")
        self.assertEqual(next_department(hospital(1, names=("Allgemeine Innere", "Allgemeine Chirurgie"))), "Unfallchirurgie")
        self.assertIsNone(next_department(hospital(1, names=("Allgemeine Innere", "Kardiologie", "Neurologie"),
                                                   building=("Allgemeine Chirurgie",))))
        self.assertIsNone(next_department(hospital(1)))


class HospitalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.manager = mock.Mock(dry_run=False)
        self.manager._can_spend.return_value = True
        self.manager._act.return_value = True
        page = "".join(extension_row(n, "", i) for i, n in enumerate((*DEPARTMENTS, LARGE)))
        self.manager.api.get_html.side_effect = lambda path: LEVEL if path.endswith("/expand") else page

    def run_once(self, buildings):
        return HospitalUpgrades(StationBuilder(self.manager, {}, path=Path(self.tmp.name) / "builds.json")).run(buildings)

    def built(self):
        return [(c.args[1], c.kwargs["building"]) for c in self.manager._act.call_args_list]

    def test_kinds_take_turns_until_the_daily_limit(self):
        hospitals = [hospital(i, 30, lat=49 + i / 100) for i in range(9)] + [hospital(9, 0, names=(), lat=49.05)]
        for _ in range(hospital_upgrades.MAX_PER_DAY + 2):
            self.run_once(hospitals)
        texts = [t for t, _ in self.built()]
        self.assertEqual(len(texts), hospital_upgrades.MAX_PER_DAY)
        self.assertIn(LARGE, texts[0])
        self.assertIn("Allgemeine Innere", texts[1])

    def test_large_extension_only_for_one_in_five(self):
        self.assertFalse(self.run_once([hospital(i, 30) for i in range(4)]))
        self.assertFalse(self.run_once([hospital(i, 30) for i in range(8)] + [hospital(9, 0, names=(*DEPARTMENTS, LARGE))]))
        self.manager._act.assert_not_called()

    def test_level_only_when_full(self):
        self.assertFalse(self.run_once([hospital(1, 14, level=5)]))
        self.assertTrue(self.run_once([hospital(1, 15, level=5)]))
        self.assertEqual(self.manager._act.call_args.kwargs["cost"], 19000)
        self.assertEqual(self.manager._act.call_args.kwargs["method"], "GET")

    def test_nothing_while_building_disabled_or_without_money(self):
        busy = hospital(1, 30, level=5, names=(), building=("Allgemeine Innere",))
        self.assertFalse(self.run_once([busy, {**hospital(2, 30, level=5), "enabled": False}]))
        self.manager._can_spend.return_value = False
        self.assertFalse(self.run_once([hospital(3, 30, level=5, names=())]))
        self.manager._act.assert_not_called()

    def test_trial_run_remembers_nothing_and_errors_stay_inside(self):
        self.manager.dry_run = True
        self.assertTrue(self.run_once([hospital(1, 0, names=())]))
        self.assertFalse((Path(self.tmp.name) / "builds.json").exists())
        self.manager.api.get_html.side_effect = OSError("weg")
        with mock.patch.object(hospital_upgrades.activity, "log") as log:
            self.assertFalse(self.run_once([hospital(1, 0, names=())]))
        self.assertEqual(log.call_args.args[0], "error")


if __name__ == "__main__":
    unittest.main()
