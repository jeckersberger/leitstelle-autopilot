import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from missionchief import placement  # noqa: E402

LAT, LNG = 49.45, 11.08  # one degree latitude ~ 111 km


def building(lat, lng, btype=0):
    return {"latitude": lat, "longitude": lng, "building_type": btype}


def core_cluster():
    # 5x5 fire stations, ~3 km apart, around the centre
    return [building(LAT + i * 0.027, LNG + j * 0.041) for i in range(-2, 3) for j in range(-2, 3)]


class PlacementTest(unittest.TestCase):
    def test_outliers_do_not_move_the_core(self):
        buildings = core_cluster() + [building(LAT + 1.5, LNG + 2.0), building(LAT - 1.2, LNG)]
        lat, lng, radius = placement.core_area(buildings)
        self.assertAlmostEqual(lat, LAT, places=2)
        self.assertAlmostEqual(lng, LNG, places=2)
        self.assertLess(radius, 15)

    def test_main_areas_and_belt(self):
        second = [building(LAT + 0.4 + i * 0.018, LNG + j * 0.027) for i in range(-1, 2) for j in range(-1, 2)]
        village = building(LAT - 0.3, LNG)
        area = placement.main_area(core_cluster() + second + [village])
        self.assertTrue(area.contains(LAT, LNG))
        self.assertTrue(area.contains(LAT + 0.4, LNG))  # a second dense spot counts as well
        self.assertTrue(area.contains(LAT + 0.4 + 0.07, LNG))  # belt: about 6 km past the edge
        self.assertFalse(area.contains(village["latitude"], village["longitude"]))

    def test_school_goes_central(self):
        lat, lng, dist = placement.central_site(core_cluster() + [building(LAT + 2, LNG + 2)])
        self.assertLess(dist, 2)


class RealSiteTest(unittest.TestCase):
    def test_largest_gap_first_only_the_same_kind_counts(self):
        town = core_cluster() + [building(LAT, LNG, 6)]
        near, far = {"lat": LAT + 0.04, "lng": LNG, "name": "near"}, {"lat": LAT + 0.07, "lng": LNG, "name": "far"}
        self.assertEqual(placement.real_site(town, {6}, 3.5, [near, far])[3], "far")
        self.assertEqual(placement.real_site(town + [building(LAT + 0.07, LNG, 4)], {6}, 3.5, [near, far])[3], "far")
        self.assertEqual(placement.real_site(town + [building(LAT + 0.07, LNG, 6)], {6}, 3.0, [near, far])[3], "near")
        self.assertIsNone(placement.real_site(town, {6}, 10.0, [near, far]))  # covered
        self.assertIsNone(placement.real_site(town, {6}, 3.5, [{"lat": LAT + 2, "lng": LNG, "name": "x"}]))


if __name__ == "__main__":
    unittest.main()
