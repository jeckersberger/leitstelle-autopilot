import tempfile
import unittest
from pathlib import Path

from missionchief import mission as mission_module
from missionchief.shortage_tracker import ShortageTracker, group_by_vehicle_type

CAPTIONS = {32: "FuStW", 103: "FuStW (DGL)", 28: "RTW", 57: "FwK", 43: "Radlader (BRmG R)"}


class GroupByTypeTest(unittest.TestCase):
    def test_police_names_count_as_one_fustw(self):
        unmet = {"FuStW": ([32], 2), "Funkstreifenwagen oder Polizeimotorräder": ([32, 95], 1),
                 "Funkstreifenwagen oder\xa0Polizeimotorrad": ([32, 95], 1), "Funkstreifenwagen\xa0(Dienstgruppenleitung)": ([103], 1)}
        self.assertEqual(group_by_vehicle_type(unmet, CAPTIONS),
                         {"FuStW": ([32, 95], 4), "FuStW (DGL)": ([103], 1)})

    def test_unknown_type_keeps_cleaned_label(self):
        self.assertEqual(group_by_vehicle_type({"Neues\xa0Fahrzeug": ([999], 1)}, CAPTIONS),
                         {"Neues Fahrzeug": ([999], 1)})

    def test_nothing_missing_is_dropped(self):
        self.assertEqual(group_by_vehicle_type({"FuStW": ([32], 0)}, CAPTIONS), {})

    def test_tracker_sums_variants_across_missions(self):
        with tempfile.TemporaryDirectory() as tmp:
            tracker = ShortageTracker(Path(tmp) / "s.json", captions=CAPTIONS)
            tracker.report(1, {"Funkstreifenwagen": ([32], 2)})
            tracker.report(2, {"Funkstreifenwagen oder Polizeimotorräder": ([32, 95], 3)})
            self.assertEqual(tracker.sample(now=100), {"FuStW": [[32, 95], 5]})

    def test_old_text_keyed_history_is_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.json"
            path.write_text('{"Funkstreifenwagen": {"ids": [32], "samples": [[1, 5]]},'
                            ' "FuStW": {"ids": [32], "samples": [[1, 2]]}}', encoding="utf-8")
            self.assertEqual(list(ShortageTracker(path, captions=CAPTIONS).history), ["FuStW"])


class PoliceNamesTest(unittest.TestCase):
    def setUp(self):
        self.vm = mission_module.vehicle_manager

    def test_dgl_needs_a_dgl_vehicle(self):
        self.assertEqual(self.vm.getID("Funkstreifenwagen (Dienstgruppenleitung)"), [103])
        self.assertEqual(self.vm.getID("Funkstreifenwagen\xa0(Dienstgruppenleitung)"), [103])

    def test_fustw_variants(self):
        self.assertEqual(self.vm.getID("Funkstreifenwagen"), [32])
        self.assertEqual(self.vm.getID("Funkstreifenwagen oder\xa0Polizeimotorräder"), [32, 95])
        self.assertEqual(self.vm.getID("Funkstreifenwagen oder Zivilstreifenwagen oder Polizeimotorrad"), [32, 95, 98])

    def test_non_breaking_spaces(self):
        self.assertEqual(self.vm.getID("Radlader\xa0(BRmG\xa0R)"), [43])


class YellowMissionTest(unittest.TestCase):
    """The list keeps showing vehicles that are on their way as missing - yellow must not count."""

    def test_yellow_mission_clears_its_shortage(self):
        from unittest import mock
        from missionchief import mission_manager
        entries = [{"href": "https://x/missions/1", "state": "yellow", "missing": "Fehlende Fahrzeuge: 14 FuStW"},
                   {"href": "https://x/missions/2", "state": "red", "missing": "Fehlende Fahrzeuge: 5 FuStW"}]
        browser = mock.Mock()
        browser.execute_script.side_effect = lambda js, *a: entries if "missionSideBarEntry" in js and "map" in js else 1
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(mission_manager, "wait_for_page"), \
                mock.patch.object(mission_manager.activity, "set_state"):
            manager = mission_manager.MissionManager(browser)
            manager.shortages = ShortageTracker(Path(tmp) / "s.json", captions=CAPTIONS)
            manager.shortages.report("1", {"FuStW": ([32], 14)})  # reported while it was red
            manager.shortages.report("2", {"FuStW": ([32], 5)})
            manager.build_missions()
            self.assertEqual(manager.shortages.sample(now=100), {"FuStW": [[32], 5]})


if __name__ == "__main__":
    unittest.main()
