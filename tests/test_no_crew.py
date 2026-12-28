import unittest
from unittest import mock

from missionchief import no_crew, utils
from tests.test_logic import FakeBox, FakeBrowser


def car(vid, status):
    return {"id": vid, "fms_real": status, "caption": "FuStW (AP)"}


@mock.patch.object(no_crew.activity, "log")
class NoCrewTest(unittest.TestCase):
    def setUp(self):
        no_crew.reset()
        self.addCleanup(no_crew.reset)

    def try_alarm(self, vid, now, status):
        no_crew.alarmed([str(vid)], now)
        no_crew.update([car(vid, status)], now + 5)  # the API still shows the old status
        no_crew.update([car(vid, status)], now + no_crew.MOVED_AFTER)

    def test_blocked_after_two_alarms_without_leaving(self, log):
        self.try_alarm(1, 1000, 2)
        self.assertFalse(no_crew.is_blocked(1, 1300))
        self.try_alarm(1, 2000, 2)
        self.assertTrue(no_crew.is_blocked("1", 2300))
        self.assertEqual([v["id"] for v in no_crew.usable([car(1, 2), car(2, 2)], 2300)], [2])
        log.assert_called_once()
        self.assertFalse(no_crew.is_blocked(1, 2300 + no_crew.BLOCK_SECONDS))  # one more try

    def test_a_repeated_alarm_does_not_restart_the_clock(self, log):
        no_crew.alarmed([1], 1000)
        no_crew.alarmed([1], 1150)
        no_crew.update([car(1, 2)], 1000 + no_crew.MOVED_AFTER)
        self.assertEqual(no_crew._strikes, {"1": 1})

    def test_a_vehicle_that_leaves_is_never_blocked(self, log):
        self.try_alarm(1, 1000, 2)
        no_crew.alarmed([1], 2000)
        no_crew.update([car(1, 3)], 2060)
        no_crew.update([car(1, 2)], 2400)  # already back
        self.try_alarm(1, 3000, 2)
        self.assertFalse(no_crew.is_blocked(1, 3300))

    @mock.patch.object(utils.time, "sleep", lambda *_: None)
    @mock.patch.object(utils.EC, "element_to_be_clickable", lambda el: (lambda driver: el))
    @mock.patch.dict(utils._claims, clear=True)
    def test_dispatch_takes_another_vehicle(self, log):
        no_crew._blocked["1"] = no_crew.time.time() + 60
        blocked, ready = FakeBox("1", 184), FakeBox("2", 184)
        self.assertEqual(utils.dispatch(FakeBrowser([blocked, ready]), {"AP": ([184], 1)}), {"AP": 1})
        self.assertFalse(blocked.selected)
        self.assertEqual(set(no_crew._sent), {"2"})


if __name__ == "__main__":
    unittest.main()
