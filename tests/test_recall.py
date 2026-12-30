import unittest
from unittest import mock

from missionchief import activity, recall

AP = 184


def mission(mid, missing=0, unmet=0):
    needs = {"FuStW (AP)": ([AP], missing)} if missing else {}
    return mock.Mock(id=str(mid), starts_at=None, list_state="red", list_missing="x" if missing else "", needs=needs,
                     unmet={"FuStW (AP)": ([AP], unmet)} if unmet else {})


def car(vid, target=None):
    return {"id": vid, "vehicle_type": AP, "fms_real": 4 if target else 2,
            "target_type": "mission" if target else None, "target_id": target}


class RecallTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, recall, "_owned", None)

    def find(self, missions, vehicles, free=None):
        recall.set_fleet(vehicles)
        return [(m.id, v["id"]) for m, v in recall.stranded(missions, lambda m: m.needs, vehicles, free or {})]

    def test_car_leaves_a_mission_the_fleet_cannot_finish(self):
        stuck, easy, hard = mission(1, missing=1), mission(2, unmet=1), mission(3, unmet=2)
        self.assertEqual(self.find([stuck, easy], [car(9, 1)]), [("1", 9)])
        self.assertEqual(self.find([stuck, hard], [car(9, 1)]), [])  # nobody else could use it
        self.assertEqual(self.find([stuck, easy], [car(9, 1), car(10)], {AP: 1}), [])  # one is free
        self.assertEqual(self.find([stuck, easy], [car(9, 1), car(10, 7)]), [])  # the second comes back some day

    def test_out_of_reach_only_with_a_known_fleet(self):
        self.assertFalse(recall.out_of_reach([AP], 2))
        recall.set_fleet([car(9)])
        self.assertTrue(recall.out_of_reach([AP], 2))
        self.assertFalse(recall.out_of_reach([AP], 1))

    def test_one_vehicle_stays_where_the_alliance_lacks_what_nobody_here_has(self):
        def at(n, needs=None, **values):
            m = mock.Mock(id=str(n), alliance=True, list_state="red", list_patients="", list_missing="x", red_since=0,
                          starts_at=None, needs=needs or {"GW-Waldbrand": ([190], 1)})
            m.configure_mock(**values)
            return m
        fleet = [{"id": n * 10 + i, "vehicle_type": t, "target_type": "mission", "target_id": n, "fms_real": 4}
                 for n in range(1, 9) for i, t in enumerate((32, 30, 2))]
        fleet[-1]["fms_real"] = 3  # still on its way to mission 8
        missions = [at(1), at(2, {"FuStW": ([32], 1)}), at(3, list_patients="2 Patienten"), at(4, alliance=False),
                    at(5, red_since=900), at(6, {"THW": ([40], 50)}), at(7, list_state="yellow"), at(8)]
        recall.set_fleet(fleet)
        with mock.patch.object(recall.planned, "can_wait", return_value=False):
            found = recall.stuck_at_alliance(missions, lambda m: m.needs, fleet, now=1000)
        self.assertEqual([(m.id, v["id"]) for m, v in found], [("1", 10), ("1", 12)])  # the fire engine stays

    def test_call_back_uses_the_game_link(self):
        api = mock.Mock()
        api.request.return_value = {"status": 200}
        with mock.patch.object(activity, "log"):
            self.addCleanup(recall._called.clear)
            self.assertEqual(recall.call_back(api, [(mission(1), car(9, 1))]), 1)
            self.assertEqual(recall.call_back(api, [(mission(1), car(9, 1))]), 0)  # the list lags behind
        self.assertTrue(api.request.call_args[0][0].startswith("/vehicles/9/backalarm"))


if __name__ == "__main__":
    unittest.main()
