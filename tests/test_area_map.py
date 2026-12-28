import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from missionchief import activity, area_map, build_zone, control, placement
from tests.test_vehicle_buyer import station


class AreaMapTest(unittest.TestCase):
    def test_view_shows_core_zone_and_missing_stations(self):
        town = [station(i, 4, 0, lat=53.5 + i / 1000) for i in range(8)] + [station(8, 2, 0, lat=53.5)]
        fire = [{"type": 0, "name": n, "lat": lat, "lng": 11.0} for n, lat in (("A", 53.5), ("B", 53.55), ("C", 53.551), ("fern", 53.7))]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(area_map.real_stations, "cached", return_value=fire) as cached, \
                mock.patch.object(build_zone, "ZONE_FILE", Path(folder) / "zone.json"):
            path = Path(folder) / "area.json"
            self.assertIsNone(area_map.view(8, path))
            area_map.save(town + [station(50, 0, 0, lat=54.5)], path)
            view, wide = area_map.view(8, path), area_map.view(30, path)
            cached.return_value = None
            self.assertIsNone(area_map.view(8, path)["open"])
            area_map.save([], path)
            self.assertIsNone(area_map.view(8, path))
        self.assertEqual([b[2] for b in view["buildings"]], [True] * 9 + [False])
        self.assertEqual((view["built"], view["reach_km"], view["can_grow"]), (1, 8, True))
        self.assertEqual({s["name"] for s in view["open"]} - {"B", "C"}, {"A"})
        self.assertEqual((len(view["open"]), len(wide["open"])), (2, 3))  # B and C are neighbours: one is enough

    def test_new_width_loads_its_region_right_away(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(area_map, "AREA_FILE", Path(folder) / "area.json"), \
                mock.patch.object(build_zone, "ZONE_FILE", Path(folder) / "zone.json"), \
                mock.patch.object(area_map.threading, "Thread") as thread:
            area_map.prepare(12)
            thread.assert_not_called()  # no buildings known yet
            area_map.save([station(1, 0, 0, lat=53.5)])
            area_map.prepare(12)
            self.assertEqual(thread.call_args.kwargs["args"][2:], (12, None))

    def test_belt_width(self):
        area = placement.main_area([station(1, 0, 0, lat=53.5)])
        self.assertFalse(area.contains(53.6, 11.0))  # 11 km
        with mock.patch.object(placement, "belt_km", 12):
            self.assertTrue(area.contains(53.6, 11.0))

    def test_zone_gets_further_strips_and_starts_again_with_a_new_width(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(activity, "log"), \
                mock.patch.object(build_zone, "ZONE_FILE", Path(folder) / "zone.json"), \
                mock.patch.multiple(placement, belt_km=8, strips=1, fixed_core=None):
            build_zone.apply(20)
            self.assertIsNone(build_zone.grown_at(build_zone.read(20)))
            self.assertTrue(build_zone.grow())
            self.assertEqual(activity.log.call_args.args[0], "zone")
            self.assertAlmostEqual(build_zone.grown_at(build_zone.read(20)), time.time(), delta=5)
            self.assertIsNone(build_zone.grown_at(build_zone.read(5)))  # another width starts again
            build_zone.apply(20)  # as after a restart
            self.assertEqual(placement.reach_km(), 40)
            self.assertTrue(build_zone.grow())
            self.assertFalse(build_zone.grow())  # 80 km would be too far
            build_zone.apply(5)
            self.assertEqual(placement.reach_km(), 5)

    def test_core_stays_while_the_bot_builds(self):
        town = [station(i, 0, 0, lat=53.5 + i / 1000) for i in range(9)]
        suburb = [station(20 + i, 2, 0, lat=53.56 + i / 1000) for i in range(9)]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(build_zone, "ZONE_FILE", Path(folder) / "zone.json"), \
                mock.patch.multiple(placement, belt_km=8, strips=1, fixed_core=None):
            build_zone.fix_core(town)
            build_zone.apply(8)
            build_zone.fix_core(town + suburb)
            self.assertEqual(len(placement.main_area(town + suburb).main), 9)
            build_zone.apply(9)  # a new width starts from today's buildings
            build_zone.fix_core(town + suburb)
            self.assertEqual(len(placement.main_area(town + suburb).main), 18)
            build_zone.fix_core([station(1, 0, 0, lat=48.0)])  # another account
            self.assertEqual(placement.fixed_core, [(48.0, 11.0)])

    def test_belt_switch_is_validated(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "control.json")
            self.assertEqual(control.update({"belt_km": 15}, path), {"belt_km": 15})
            for wrong in (True, 1, 31, 8.5, "8"):
                with self.assertRaises(ValueError):
                    control.update({"belt_km": wrong}, path)


if __name__ == "__main__":
    unittest.main()
