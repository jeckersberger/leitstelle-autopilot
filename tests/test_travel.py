import unittest
from unittest import mock

from missionchief import travel, utils
from missionchief.alliance_missions import nearly_done_first
from missionchief.mission import Mission
from missionchief.mission_manager import needs_attention
from missionchief.travel import Travel, too_far

LF, RTW = 0, 28


def mission(lat, alliance=True):
    m = Mission(mock.Mock(), "https://x/missions/1")
    m.list_state, m.alliance, m.position = "red", alliance, (lat, 11.0)
    return m


class TravelTest(unittest.TestCase):
    def setUp(self):
        self.api = mock.Mock()
        self.api.buildings.return_value = [{"id": 1, "latitude": 49.0, "longitude": 11.0}, {"id": 2, "latitude": 49.3, "longitude": 11.0}]
        self.fleet = [{"building_id": 1, "vehicle_type": LF}, {"building_id": 2, "vehicle_type": RTW}]

    def test_small_account_leaves_out_what_is_far_from_its_fire_engine(self):
        near, far, own = mission(49.05), mission(49.25), mission(49.25, alliance=False)
        Travel(self.api).update([near, far, own], self.fleet)
        self.assertEqual([too_far(m) for m in (near, far, own)], [False, True, False])
        self.assertEqual([needs_attention(m) for m in (near, far, own)], [True, False, True])

    def test_a_large_one_goes_further(self):
        m = mission(49.15)  # 17 km
        Travel(self.api).update([m], self.fleet * travel.SMALL_FLEET)
        self.assertFalse(too_far(m))

    def test_nearest_mission_first(self):
        far, near = mission(49.08), mission(49.02)
        Travel(self.api).update([far, near], self.fleet)
        self.assertEqual(sorted([far, near], key=nearly_done_first), [near, far])

    def test_unknown_position_is_no_reason_to_stay(self):
        m = mission(49.5)
        m.position = None
        Travel(self.api).update([m], self.fleet)
        self.assertFalse(too_far(m))

    def test_only_alliance_missions_have_a_limit_when_alarming(self):
        for alliance, limits in ((True, (10,)), (False, ())):
            m = mission(49.0, alliance)
            m.max_km = 10
            with mock.patch("missionchief.mission.dispatch") as dispatch:
                m._dispatch({"LF": ([LF], 1)})
            self.assertEqual(dispatch.call_args.args[2:], limits)

    def test_no_further_pages_are_loaded_once_the_limit_is_reached(self):
        with mock.patch.object(utils, "_leave_out_far", return_value=True), mock.patch.object(utils, "_find_checkboxes", return_value=[]), \
                mock.patch.object(utils, "_show_all_groups"), mock.patch.object(utils, "_load_missing_vehicles") as load, \
                mock.patch.object(utils, "WebDriverWait"):
            self.assertEqual(utils.dispatch(mock.Mock(), {"LF": ([LF], 1)}, 10), {"LF": 0})
        load.assert_not_called()


if __name__ == "__main__":
    unittest.main()
