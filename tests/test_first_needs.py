import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from missionchief import first_needs, placement, station_needs
from missionchief.first_needs import FirstNeeds
from missionchief.paths import VEHICLES_FILE

TYPES = {int(k): v for k, v in json.loads(VEHICLES_FILE.read_text(encoding="utf-8")).items()}
FORM = "".join(f'<input value="Bauen {p} Credits" id="build_credits_{k}">' for k, p in ((4, "200.000"), (8, "500.000")))
CELL = ('<tr><td><b>Zelle</b></td><td>7 Tage</td><td><a class="btn btn-success" '
        'href="/buildings/2/extension/credits/0?redirect_building_id=2">25.000 Credits</a></td></tr>')
FIRE = {"id": 1, "building_type": 0, "caption": "FF", "extensions": []}
POLICE = {"id": 2, "building_type": 6, "caption": "PI", "extensions": []}
HIGHWAY, ENGINE = 184, 0


class FirstNeedsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "no_target.json"
        patcher = mock.patch.object(first_needs, "NO_TARGET_FILE", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.manager = mock.Mock(vehicle_types=TYPES, open_courses=[])
        self.manager._can_spend.return_value = True
        self.manager.shortages.demand.return_value = {}
        self.manager.api.get_html.side_effect = lambda path: FORM if path == "/buildings/new" else CELL
        self.builder = mock.Mock(builds=[])
        self.builder._site.return_value = (49.4, 11.3, 1.0, "Klinik")

    def run_needs(self, *buildings):
        needs = FirstNeeds(self.manager, self.builder)
        needs.run(list(buildings), [])
        return needs

    def test_nothing_without_a_demand(self):
        self.assertIsNone(self.run_needs(FIRE, POLICE).saving)
        self.manager._act.assert_not_called()
        self.builder._build.assert_not_called()
        self.manager._build_school.assert_not_called()

    def test_hospital_after_a_few_patients_and_only_the_first(self):
        first_needs.remember_transports(["patient"] * (first_needs.MIN_REPORTS - 1) + ["no target", "prisoner"])
        self.run_needs(FIRE)
        self.builder._build.assert_not_called()
        first_needs.remember_transports(["patient"])
        self.run_needs(FIRE)
        self.builder._build.assert_called_once()
        self.run_needs(FIRE, {"id": 3, "building_type": 4, "caption": "KH"})
        self.builder._build.assert_called_once()

    def test_hospital_at_once_when_nobody_takes_a_patient(self):
        first_needs.remember_transports(["no hospital"])
        self.run_needs(FIRE)
        self.builder._build.assert_called_once()

    def test_old_reports_do_not_count(self):
        self.path.write_text(json.dumps([{"ts": time.time() - 2 * 86400, "kind": "no hospital"}] * 9), encoding="utf-8")
        self.run_needs(FIRE)
        self.builder._build.assert_not_called()

    def test_cell_at_a_police_station_one_at_a_time(self):
        first_needs.remember_transports(["no cell"] * first_needs.MIN_REPORTS)
        self.run_needs(FIRE, POLICE)
        self.assertEqual(self.manager._act.call_args.kwargs["cost"], 25_000)
        self.run_needs(FIRE, {**POLICE, "extensions": [{"caption": "Zelle", "available": False}]})
        self.builder.builds.append({"ts": time.time(), "cell": True})
        self.run_needs(FIRE, POLICE)
        self.manager._act.assert_called_once()

    def test_school_for_the_vehicle_missing_most(self):
        self.manager.shortages.demand.return_value = {"FuStW (AP)": ([HIGHWAY], 2), "LF 20": ([ENGINE], 1)}
        self.run_needs(FIRE, POLICE)
        self.assertEqual(self.manager._build_school.call_args.args[0], 8)
        self.assertEqual(self.manager._build_school.call_args.args[4], 500_000)

    def test_no_school_while_others_are_missing_more_or_it_exists(self):
        self.manager.shortages.demand.return_value = {"FuStW (AP)": ([HIGHWAY], 1), "LF 20": ([ENGINE], 2)}
        self.run_needs(FIRE, POLICE)
        self.manager.shortages.demand.return_value = {"FuStW (AP)": ([HIGHWAY], 2)}
        self.run_needs(FIRE, POLICE, {"id": 4, "building_type": 8, "caption": "Schule", "extensions": []})
        self.manager._build_school.assert_not_called()

    def test_no_school_while_the_alliance_has_the_course(self):
        self.manager.shortages.demand.return_value = {"FuStW (AP)": ([HIGHWAY], 2)}
        self.manager.open_courses = [{"key": "highway_police"}]
        self.run_needs(FIRE, POLICE)
        self.manager._build_school.assert_not_called()

    def test_saves_up_when_it_is_too_expensive(self):
        self.manager._can_spend.return_value = False
        self.manager.shortages.demand.return_value = {"FuStW (AP)": ([HIGHWAY], 2)}
        what, price = self.run_needs(FIRE, POLICE).saving
        self.assertIn("Polizeischule", what)
        self.assertEqual(price, 500_000)
        self.manager._build_school.assert_not_called()

    def test_even_a_single_station_has_a_site_for_the_school(self):
        self.assertIsNotNone(placement.central_site([{**FIRE, "latitude": 49.38, "longitude": 11.33}]))

    def test_every_course_in_the_game_has_a_school(self):
        categories = {c for t in TYPES.values() for c in (t["staff"].get("training") or {})}
        self.assertEqual(categories - set(station_needs.SCHOOL_OF), set())


if __name__ == "__main__":
    unittest.main()
