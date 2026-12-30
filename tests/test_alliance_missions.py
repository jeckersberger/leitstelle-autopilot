import unittest
from unittest import mock

from missionchief import activity, planned, mission as mission_module, mission_manager
from missionchief.alliance_missions import JOIN_WITH, Spare, limit_to_spare, share_places, spare_vehicles, wants_to_join, \
    without_coming

LF, AP, RTW = 30, 184, 28


def make(mid, alliance=False, state="red", unmet=None):
    m = mission_module.Mission(browser=mock.Mock(), href=f"https://x/missions/{mid}")
    m.alliance, m.list_state, m.unmet = alliance, state, unmet or {}
    return m


class SpareTest(unittest.TestCase):
    def test_half_the_fleet_and_what_own_missions_need_stays(self):
        fleet = [{"vehicle_type": t} for t in [LF] * 10 + [AP] * 9 + [RTW] * 3]
        own = [make(1, unmet={"FuStW (AP)": ([AP], 1)})]
        self.assertEqual(spare_vehicles(fleet, {LF: 8, AP: 9, RTW: 2}, own), {LF: 3})

    def test_guaranteed_share_even_when_own_missions_wait(self):
        fleet = [{"vehicle_type": RTW, "target_type": "mission", "target_id": 7}] * 2 + [{"vehicle_type": RTW}] * 48
        own = [make(1, unmet={"RTW": ([RTW], 30)})]
        self.assertEqual(spare_vehicles(fleet, {RTW: 9}, own, {"7"}), {RTW: 3})  # 10 % of 50, 2 already there
        self.assertEqual(spare_vehicles(fleet, {RTW: 1}, own, {"7"}), {RTW: 1})

    def test_rarely_used_vehicles_stay_only_as_often_as_needed(self):
        drone, uas = 126, 127
        fleet = [{"vehicle_type": t} for t in [drone] * 4 + [uas] * 2 + [LF] * 10]
        free, need = {drone: 4, uas: 2, LF: 10}, {"Drohneneinheit": ([drone, uas], 9)}
        before = spare_vehicles(fleet, free, [])  # not measured yet: half of each type, at least two
        self.assertEqual(before, {drone: 2, LF: 5})
        spare = spare_vehicles(fleet, free, [], peaks={drone: 1, LF: 8})
        self.assertEqual(spare, {drone: 3, uas: 2, LF: 5})  # the often used LF as before
        unused = spare_vehicles(fleet, free, [], peaks={LF: 8})
        self.assertEqual(limit_to_spare(need, unused), {"Drohneneinheit": ([drone, uas], 5)})  # one of all stays
        self.assertEqual(limit_to_spare(need, unused), {})
        waiting = [make(1, unmet=need)]
        self.assertEqual(spare_vehicles(fleet, free, waiting, peaks={LF: 8}), {LF: 5})

    def test_only_as_many_stay_as_own_missions_used_at_once(self):
        fleet = [{"vehicle_type": LF}] * 100
        self.assertEqual(spare_vehicles(fleet, {LF: 100}, [], peaks={LF: 20}), {LF: 76})  # 20 and a margin
        self.assertEqual(spare_vehicles(fleet, {LF: 100}, [], peaks={LF: 90}), {LF: 50})  # never more than half
        there = [{"vehicle_type": LF, "target_type": "mission", "target_id": 1}] * 20 + [{"vehicle_type": LF}] * 80
        self.assertEqual(spare_vehicles(there, {LF: 80}, [make(1)], peaks={LF: 20}), {LF: 76})  # they are out already

    def test_alliance_mission_is_tried_again_after_a_minute(self):
        m = make(1, alliance=True)
        m.joined, m.last_status, m.free_at_failure, m.failed_at = True, "error", {(RTW,): 5}, planned.time.time()
        self.assertFalse(mission_manager.is_hopeless(m, {RTW: 5}))
        m.alliance = False
        self.assertTrue(mission_manager.is_hopeless(m, {RTW: 5}))

    def test_a_rare_vehicle_already_at_an_own_mission_is_not_kept_twice(self):
        fleet = [{"vehicle_type": AP, "target_type": "mission", "target_id": 1}] + [{"vehicle_type": AP}] * 3
        self.assertEqual(spare_vehicles(fleet, {AP: 3}, [make(1)], peaks={AP: 1}), {AP: 3})
        self.assertEqual(spare_vehicles(fleet, {AP: 3}, [], peaks={AP: 1}), {AP: 2})

    def test_guaranteed_places_with_hundreds_of_own_missions(self):
        due = [make(i) for i in range(300)] + [make(1000 + i, alliance=True) for i in range(20)]
        chosen = [m.alliance for m in share_places(due, 15)]
        self.assertEqual((sum(chosen), len(chosen), chosen[0]), (5, 15, False))
        self.assertTrue(all(sum(chosen[i:i + 3]) == 1 for i in range(0, 15, 3)))  # at the same time, not one after the other
        few = due[:4] + due[300:]
        self.assertEqual(sum(m.alliance for m in share_places(few, 15)), 11)  # free places are used

    def test_missions_of_one_cycle_share_the_stock(self):
        spare = Spare({LF: 3})
        self.assertEqual(limit_to_spare({"LF": ([LF, 99], 2), "RTW": ([RTW], 1)}, spare), {"LF": ([LF], 2)})
        self.assertEqual(limit_to_spare({"LF": ([LF], 5)}, spare), {"LF": ([LF], 1)})
        self.assertEqual(limit_to_spare({"LF": ([LF], 5)}, spare), {})

    def test_litres_are_limited_by_the_number_of_vehicles(self):
        weight = lambda type_id, vehicle_id: 2000  # noqa: E731
        self.assertEqual(limit_to_spare({"Wasser (l)": ([LF], 90000, weight)}, Spare({LF: 3})),
                         {"Wasser (l)": ([LF], 6000, weight)})


class ManagerTest(unittest.TestCase):
    ENTRIES = [{"href": "https://x/missions/1", "state": "red", "name": "Eigener, Ort"},
               {"href": "https://x/missions/2", "state": "red", "name": "Fremder, Ort", "alliance": True}]

    def build(self, help_alliance):
        browser = mock.Mock()
        browser.execute_script.side_effect = lambda js, *a: self.ENTRIES if "map(" in js else 2
        manager = mission_manager.MissionManager(browser)
        manager.help_alliance = help_alliance
        with mock.patch.object(activity, "set_state") as state, mock.patch.object(mission_manager, "wait_for_page"):
            manager.build_missions()
        return manager, state.call_args.kwargs

    def test_alliance_missions_are_counted_apart(self):
        manager, state = self.build(True)
        self.assertEqual((len(manager.missions), state["missions_total"], state["alliance_missions"]), (2, 1, 1))
        self.assertEqual([w["name"] for w in state["waiting"]], ["Eigener"])
        self.assertEqual([m.id for m in manager.own_missions()], ["1"])

    def test_switched_off(self):
        self.assertEqual(list(self.build(False)[0].missions), ["1"])

    def test_no_shortage_from_the_alliance(self):
        other = make(2, alliance=True, unmet={"LF": ([LF], 5)})
        manager = mission_manager.MissionManager(mock.Mock())
        manager.shortages = mock.Mock()
        manager._report_shortage(other)
        manager.shortages.report.assert_called_once_with("2", {})


class DispatchTest(unittest.TestCase):
    def test_only_spare_vehicles_are_sent(self):
        m = make(5, alliance=True)
        m.spare = Spare()
        with mock.patch.multiple(m, _open=mock.DEFAULT, _collect_event_item=mock.DEFAULT, create=True,
                                 _transport_prisoners=mock.DEFAULT, _exists=mock.Mock(return_value=False),
                                 _read_title=mock.Mock(return_value="Brand"), _patient_count=mock.Mock(return_value=0),
                                 _read_missing=mock.Mock(return_value=({"RTW": 3}, True)),
                                 _read_capacity=mock.Mock(return_value={})), \
                mock.patch.object(mission_module, "alerts", return_value={}), \
                mock.patch.object(mission_module, "learn_requirements"), mock.patch.object(activity, "log") as log, \
                mock.patch.object(mission_module, "dispatch",
                                  side_effect=lambda b, w: {k: v[1] for k, v in w.items()}) as dispatch:
            self.assertEqual(m._process(), "sent")  # nothing to spare, but one fire engine takes part
            self.assertEqual([list(c.args[1]) for c in dispatch.call_args_list], [[], ["LF"]])
            self.assertEqual(m._process(), "error")
            self.assertEqual(dispatch.call_args.args[1], {})  # only once
            m.spare = Spare({RTW: 2})
            self.assertEqual(m._process(), "sent")
        self.assertEqual([v[1] for v in dispatch.call_args.args[1].values()], [2])
        self.assertTrue(log.call_args.args[1].startswith("Verband: Brand"))


class HandoverTest(unittest.TestCase):
    def test_ambulance_leaves_while_the_mountain_rescue_is_on_its_way(self):
        m = make(7, state="yellow")
        m.list_name = "Übergabeort, 91227 Leinburg"
        self.assertTrue(mission_manager.needs_attention(m))
        m.browser.execute_script.return_value = []
        m.browser.find_elements.return_value = []
        with mock.patch.multiple(m, _open=mock.DEFAULT, _collect_event_item=mock.DEFAULT, _transport_prisoners=mock.DEFAULT,
                                 _exists=mock.Mock(side_effect=lambda i: i == "mission_vehicle_driving"), _patient_count=mock.Mock(return_value=0),
                                 _read_title=mock.Mock(return_value="ÜBERGABEORT")), mock.patch.object(activity, "log"), \
                mock.patch.object(mission_module, "dispatch", return_value={"RTW": 1}) as dispatch:
            self.assertEqual((m._process(), m._process()), ("sent", "waiting"))
        dispatch.assert_called_once_with(m.browser, {"RTW": ([RTW], 1)})
        self.assertFalse(mission_manager.needs_attention(m))


class OthersTest(unittest.TestCase):
    def test_what_the_others_have_on_the_way_is_taken_off(self):
        water = lambda type_id, vehicle_id: 2000  # noqa: E731
        wanted = {"LF oder RTW": ([LF, RTW], 2), "RTW": ([RTW], 2), "Wasser (l)": ([LF], 6000, water)}
        self.assertEqual(without_coming(wanted, {RTW: 3, LF: 2}), {"Wasser (l)": ([LF], 2000, water)})
        self.assertEqual(without_coming(wanted, {RTW: 1}),
                         {"LF oder RTW": ([LF, RTW], 2), "RTW": ([RTW], 1), "Wasser (l)": ([LF], 6000, water)})

    def test_the_rest_is_sent_while_they_drive(self):
        m = make(5, alliance=True, state="yellow")
        m.joined, m.spare = True, Spare({RTW: 9})
        m.browser.execute_script.side_effect = lambda js, table: [RTW, RTW, LF]
        with mock.patch.multiple(m, _open=mock.DEFAULT, _collect_event_item=mock.DEFAULT, _transport_prisoners=mock.DEFAULT,
                                 _read_missing=mock.Mock(return_value=({"RTW": 3}, True)),
                                 _read_capacity=mock.Mock(return_value={}), _patient_count=mock.Mock(return_value=0),
                                 _exists=mock.Mock(return_value=True), _read_title=mock.Mock(return_value="Brand")), \
                mock.patch.object(activity, "log"), mock.patch.object(mission_module, "alerts", return_value={}), \
                mock.patch.object(mission_module, "learn_requirements"), \
                mock.patch.object(mission_module, "dispatch", return_value={"RTW": 1}) as dispatch:
            self.assertEqual(m._process(), "waiting")  # it may just be leaving or arriving
            dispatch.assert_not_called()
            self.assertEqual(m._process(), "sent")
        self.assertEqual([v[1] for v in dispatch.call_args.args[1].values()], [1])

    def test_opened_while_they_drive_only_if_something_is_missing(self):
        m = make(5, alliance=True, state="yellow")
        m.joined = True
        self.assertFalse(mission_manager.needs_attention(m))
        m.list_missing = "Fehlende Fahrzeuge: 1 RTW"
        self.assertTrue(mission_manager.needs_attention(m))
        m.alliance = False
        self.assertTrue(mission_manager.needs_attention(m))


class JoinTest(unittest.TestCase):
    def test_only_alliance_missions_without_an_own_vehicle(self):
        m = make(1, alliance=True, state="yellow")
        self.assertTrue(wants_to_join(m) and mission_manager.needs_attention(m))
        self.assertFalse(wants_to_join(make(2, state="yellow")))
        m.may_join = False  # an own mission waits for a fire engine
        self.assertFalse(mission_manager.needs_attention(m))
        m.may_join, m.starts_at = True, planned.time.time() + 5000  # begins much later
        self.assertFalse(mission_manager.needs_attention(m))
        m.starts_at, m.joined = None, True
        self.assertFalse(mission_manager.needs_attention(m))

    def test_opened_although_what_it_lacks_is_not_there(self):
        m = make(1, alliance=True)
        m.list_missing = "Fehlende Fahrzeuge: 1 RTW"
        self.assertFalse(mission_manager.is_hopeless(m, {JOIN_WITH[0]: 1, RTW: 0}))
        self.assertTrue(mission_manager.is_hopeless(m, {JOIN_WITH[0]: 0, RTW: 0}))

    def test_joins_while_the_others_are_on_their_way(self):
        m = make(5, alliance=True, state="yellow")
        m.browser.execute_script.return_value = [RTW]
        with mock.patch.multiple(m, _open=mock.DEFAULT, _collect_event_item=mock.DEFAULT, _transport_prisoners=mock.DEFAULT,
                                 _read_missing=mock.Mock(return_value=({"RTW": 1}, True)),
                                 _read_capacity=mock.Mock(return_value={}), _patient_count=mock.Mock(return_value=0),
                                 _exists=mock.Mock(return_value=True), _read_title=mock.Mock(return_value="Brand")), \
                mock.patch.object(activity, "log"), mock.patch.object(mission_module, "alerts", return_value={}), \
                mock.patch.object(mission_module, "learn_requirements"), \
                mock.patch.object(mission_module, "dispatch", return_value={"LF": 1}) as dispatch:
            self.assertEqual(m._process(), "sent")
            self.assertEqual(m._process(), "done")
        dispatch.assert_called_once()
        self.assertFalse(m.alarmed)  # what it needs itself is still looked at later

    def test_the_game_list_says_who_takes_part(self):
        browser = mock.Mock()
        entry = {"href": "https://x/missions/2", "state": "green", "alliance": True, "joined": True}
        browser.execute_script.side_effect = lambda js, *a: [entry] if "map(" in js else 2
        manager = mission_manager.MissionManager(browser)
        with mock.patch.object(activity, "set_state"), mock.patch.object(mission_manager, "wait_for_page"):
            manager.build_missions()
        self.assertTrue(manager.missions["2"].joined)


if __name__ == "__main__":
    unittest.main()
