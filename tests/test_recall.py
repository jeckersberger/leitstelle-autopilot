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
