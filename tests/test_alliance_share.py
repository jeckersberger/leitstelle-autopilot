import unittest
from unittest import mock

from missionchief import alliance_share
from missionchief.alliance_share import MAX_PER_CYCLE, MAX_TRIES, AllianceShare


@mock.patch.object(alliance_share.activity, "log")
class AllianceShareTest(unittest.TestCase):
    def setUp(self):
        self.browser = mock.Mock()
        self.answer = {}
        self.browser.execute_async_script.side_effect = lambda js, ids, n: {i: self.answer.get(i, "shared") for i in ids}
        self.share = AllianceShare(self.browser)

    def test_every_mission_once_and_long_lists_in_steps(self, log):
        ids = [str(i) for i in range(MAX_PER_CYCLE + 3)]
        self.assertEqual([self.share.run(ids) for _ in range(3)], [MAX_PER_CYCLE, 3, 0])
        self.assertEqual(self.browser.execute_async_script.call_count, 2)
        self.assertEqual(self.share.run(ids + ["new"]), 1)

    def test_missions_without_button_are_not_reported(self, log):
        self.answer = {"1": "no button"}
        self.assertEqual(self.share.run(["1"]), 0)
        self.share.run(["1"])
        self.assertEqual(self.browser.execute_async_script.call_count, 1)
        log.assert_not_called()

    def test_errors_are_retried_but_not_forever(self, log):
        self.answer = {"1": "error"}
        for _ in range(MAX_TRIES + 2):
            self.share.run(["1"])
        self.assertEqual(self.browser.execute_async_script.call_count, MAX_TRIES)


if __name__ == "__main__":
    unittest.main()
