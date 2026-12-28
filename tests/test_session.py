import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import activity, session


class SuperviseTest(unittest.TestCase):
    def run_with(self, results, seconds=0):
        """results: exceptions or None (normal end), one per session; returns (outcome, pauses)."""
        now, pauses = [0.0], []

        def run_session():
            now[0] += seconds
            result = results.pop(0)
            if result:
                raise result

        with mock.patch.object(activity, "log"), mock.patch.object(activity, "set_state"):
            return session.supervise(run_session, sleep=pauses.append, clock=lambda: now[0]), pauses

    def test_new_session_after_crashes_with_growing_pauses(self):
        self.assertEqual(self.run_with([RuntimeError("chrome not reachable"), session.SessionLost(""), None]),
                         (True, [30, 60]))

    def test_pause_is_short_again_after_a_long_session(self):
        self.assertEqual(self.run_with([RuntimeError("x")] * 3 + [None], seconds=3600), (True, [30, 30, 30]))

    def test_wrong_password_is_not_tried_forever(self):
        results = [session.LoginRejected("nein") for _ in range(9)]
        self.assertEqual(self.run_with(results), (False, [30, 60]))
        self.assertEqual(len(results), 6)


class ChecksTest(unittest.TestCase):
    def test_dead_browser_is_noticed(self):
        class Dead:
            @property
            def current_url(self):
                raise RuntimeError("invalid session id")

        session.check_browsers([mock.Mock()])
        with self.assertRaises(session.SessionLost):
            session.check_browsers([mock.Mock(), Dead()])

    def test_only_one_bot_at_a_time(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bot.lock"
            first = session.acquire_lock(path)
            self.assertIsNotNone(first)
            self.assertIsNone(session.acquire_lock(path))
            first.close()
            again = session.acquire_lock(path)
            self.assertIsNotNone(again)
            again.close()


if __name__ == "__main__":
    unittest.main()
