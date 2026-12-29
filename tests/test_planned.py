import time
import unittest
from unittest import mock

from missionchief import activity, mission_manager
from missionchief.planned import LEAD_SECONDS, can_wait, start_time

NOW = 1_000_000


def entry(mid, minutes, state="red", **more):
    return {"href": f"https://x/missions/{mid}", "state": state, "name": "Gebäudesprengung, Ort", "planned": True,
            "starts": minutes and time.time() + minutes * 60, "missing": "Fehlende Fahrzeuge: 1 RTW", **more}


class StartTimeTest(unittest.TestCase):
    def test_start_from_the_page(self):
        self.assertEqual(start_time({"planned": True, "starts": NOW + 6320}, now=NOW), NOW + 6320)

    def test_other_missions_have_none(self):
        self.assertIsNone(start_time({"starts": NOW + 5}, now=NOW))

    def test_unknown_start_waits_a_minute_only(self):
        first = start_time({"planned": True}, now=NOW)
        self.assertTrue(can_wait(mock.Mock(starts_at=first), NOW))
        later = start_time({"planned": True}, first, NOW + 61)
        self.assertFalse(can_wait(mock.Mock(starts_at=later), NOW + 61))  # e.g. running and short of a vehicle

    def test_known_start_is_kept(self):
        self.assertEqual(start_time({"planned": True}, NOW - 5, NOW), NOW - 5)


class ManagerTest(unittest.TestCase):
    def build(self, *entries):
        browser = mock.Mock()
        browser.execute_script.side_effect = lambda js, *a: list(entries) if "map(" in js else 2
        manager = mission_manager.MissionManager(browser)
        manager.shortages = mock.Mock()
        with mock.patch.object(activity, "set_state") as state, mock.patch.object(mission_manager, "wait_for_page"):
            manager.build_missions()
        return manager, state.call_args.kwargs

    def test_only_the_one_about_to_begin_is_opened(self):
        manager, state = self.build(entry(1, 105), entry(2, 20),
                                    entry(3, 60, state="green"), entry(4, None, planned=False))
        due, _ = mission_manager.select_due(list(manager.missions.values()), time.time(), 10)
        self.assertEqual(sorted(m.id for m in due), ["2", "4"])
        self.assertEqual(state["missions"], {"planned": 1, "red": 2, "green": 1})
        self.assertEqual({w["id"] for w in state["waiting"]}, {"2", "4"})
        manager.shortages.report.assert_any_call("1", {})  # nothing is bought for it yet

    def test_owed_vehicles_wait_too(self):
        m = self.build(entry(1, 105, state="yellow"))[0].missions["1"]
        m.owed = {"RTW": ([28], 1)}
        self.assertFalse(mission_manager.can_complete(m, {28: 5}))
        m.starts_at = time.time() + LEAD_SECONDS - 1
        self.assertTrue(mission_manager.can_complete(m, {28: 5}))


if __name__ == "__main__":
    unittest.main()
