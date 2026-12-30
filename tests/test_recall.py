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

    def test_two_missions_do_not_share_the_last_vehicles(self):
        def red(n, since, **needs):
            return mock.Mock(id=str(n), starts_at=None, list_state="red", list_missing="x", red_since=since,
                             needs={k: ([int(k[1:])], amount) for k, amount in needs.items()})

        def split(missions, places, free=None):
            fleet = [{"id": i, "vehicle_type": t, "fms_real": 4 if n else 2, "target_type": "mission" if n else None,
                      "target_id": n} for i, (t, n) in enumerate(places)]
            recall.set_fleet(fleet)
            return [(m.id, v["id"]) for m, v in recall.split_up(missions, lambda m: m.needs, fleet, free or {})]

        with mock.patch.object(recall.planned, "can_wait", return_value=False):
            old, new = red(1, 10, t75=1), red(2, 20, t75=1)
            self.assertEqual(split([new, old], [(75, 1), (75, 2)]), [("2", 1)])  # the longest waiting one is finished first
            self.assertEqual(split([new, old], [(75, 1), (75, 2), (75, None)], {75: 1}), [])  # one is free anyway
            self.assertEqual(split([old], [(75, 1), (75, 7)]), [])  # the other mission is not waiting
            self.assertEqual(split([red(1, 10, t75=2), new], [(75, 1), (75, 2), (75, 2)]), [("1", 0)])  # closest to its number
            self.assertEqual(split([old, new], [(75, 1), (75, 2)] + [(75, 7)] * 9), [])  # more than a small fleet
            self.assertEqual(split([red(1, 10, t28=1), red(2, 20, t28=1)], [(28, 1), (28, 2)]), [])  # with their patients
            # lacks something nobody has: gives its vehicle to the one that can be finished
            self.assertEqual(split([red(1, 10, t75=1, t99=1), new], [(75, 1), (75, 2)]), [("1", 0)])
            # two scarce kinds: both go to the same mission
            both = [red(1, 10, t75=1, t76=1), red(2, 20, t75=1, t76=1)]
            self.assertEqual(split(both, [(75, 1), (75, 2), (76, 1), (76, 2)]), [("2", 1), ("2", 3)])

    def test_a_few_vehicles_only_go_together(self):
        recall.set_fleet([{"vehicle_type": 75}] * 3 + [{"vehicle_type": 0}] * 50, {75: 3, 0: 1})
        needs = {"FLF": ([75], 2), "LF": ([0], 4)}
        self.assertEqual(recall.together(needs), needs)  # of many a part may go ahead
        self.assertEqual(recall.together(needs), {"LF": ([0], 4)})  # another browser took two, the last one waits
        self.assertEqual(recall.together({"FLF": ([75], 1)}), {"FLF": ([75], 1)})
        recall._owned = None
        self.assertEqual(recall.together(needs), needs)  # fleet unknown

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
