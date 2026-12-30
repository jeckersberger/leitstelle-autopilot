import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from missionchief import account, accounts, activity, launcher, paths

CONFIG = "[DEFAULT]\nemail = eins@example.org\npassword = geheim\nserver = de\nparallel_browsers = 4\ndry_run = 0\ndashboard_port = 9100\n"


class Accounts(unittest.TestCase):
    """A bot folder of its own with one account."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        for patcher in (mock.patch.multiple(paths, USER_DIR=self.home, APP_DATA_DIR=self.home), mock.patch.object(activity, "log"),
                        mock.patch.object(activity, "set_state")):
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ("config", "runtime"):
            (self.home / name).mkdir()
        accounts.config_file(1).write_text(CONFIG, encoding="utf-8")

    def write_state(self, n, status="running", age=0):
        path = paths.account_dir(n) / "runtime" / "state.json"
        path.write_text(json.dumps({"status": status, "updated": time.time() - age, "missions": {"red": 3}}), encoding="utf-8")


class SlotTest(Accounts):
    def test_the_first_account_stays_where_it_was(self):
        self.assertEqual(accounts.slots(), [1])
        self.assertEqual(paths.account_dir(1), self.home)
        self.assertEqual(paths.lock_file(1).name, "bot.lock")

    def test_a_new_account_gets_settings_but_no_credentials_and_buys_nothing(self):
        self.assertEqual(accounts.create(), 2)
        text = accounts.config_file(2).read_text(encoding="utf-8")
        self.assertNotIn("geheim", text)
        self.assertNotIn("eins@", text)
        for line in ("server = de", "parallel_browsers = 2", "dry_run = 1", "credit_reserve = 50000"):
            self.assertIn(line, text)
        self.assertEqual((accounts.slots(), accounts.port(1), accounts.port(2)), ([1, 2], 9100, 9101))
        self.assertEqual(accounts.create(), 3)
        with self.assertRaisesRegex(ValueError, "Mehr als 3"):
            accounts.create()

    def test_removed_account_is_gone_and_its_number_free_again(self):
        accounts.create()
        handle = accounts.acquire_lock(paths.lock_file(2))  # its bot is still ending
        accounts.mark_removed(2)
        self.assertEqual(accounts.slots(), [1])
        self.assertFalse(accounts.config_file(2).exists())  # the password goes at once
        accounts.sweep()
        self.assertTrue(paths.account_dir(2).exists())
        handle.close()
        self.assertEqual(accounts.create(), 2)
        with self.assertRaises(ValueError):
            accounts.mark_removed(1)
        self.assertTrue(accounts.config_file(1).exists())

    def test_silent_bot_does_not_count_as_running(self):
        self.assertFalse(accounts.active(1))
        self.write_state(1)
        self.assertTrue(accounts.active(1))
        self.write_state(1, age=600)
        self.assertEqual((accounts.active(1), accounts.state(1)["status"]), (False, "stale"))

    def test_an_account_ended_on_its_own_stays_off_until_all_are_off(self):
        accounts.create()
        self.write_state(1), self.write_state(2)
        accounts.ended(2)
        self.assertEqual(accounts.to_start(), [1])
        self.write_state(2, "stopped")
        accounts.ended(1)
        self.assertEqual(accounts.to_start(), [1, 2])

    def test_only_running_bots_are_asked_to_end(self):
        accounts.create(), accounts.create()
        self.write_state(1), self.write_state(2), self.write_state(3, "stopped")
        with mock.patch.object(accounts, "request_stop", return_value=True) as ask:
            self.assertEqual(accounts.stop_others(1, "update", sleep=lambda s: self.write_state(2, "stopped")), [2])
        ask.assert_called_once_with(2, "update")


class SameAddressTest(Accounts):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.multiple(account, CONFIG_FILE=self.home / "accounts/2/config/config.ini", ACCOUNT=2, _pending=None,
                                      _error=None, _refused=False, _active=True)
        accounts.create()
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(account.changed.clear)

    def test_two_bots_never_play_the_same_account(self):
        with self.assertRaisesRegex(ValueError, "läuft schon Account 1"):
            account.submit("EINS@example.org", "geheim")
        account.submit("zwei@example.org", "geheim")

    def test_same_address_typed_into_the_file(self):
        account._store("eins@example.org", "geheim")
        session, answers = mock.Mock(), iter([False, True, True])
        account.run(session, stop=lambda: next(answers))
        session.assert_not_called()
        self.assertIn("Account 1", account.status()["error"])

    def test_overview_hides_the_address(self):
        self.write_state(1)
        view = account.overview()
        self.assertEqual(view["accounts"][0], {"n": 1, "account": "e•••@example.org", "port": 9100, "status": "running", "red": 3})
        self.assertEqual((view["current"], view["accounts"][1]["account"], view["accounts"][1]["status"]), (2, None, "stopped"))


class StartTest(Accounts):
    def setUp(self):
        super().setUp()
        accounts.create()
        patcher = mock.patch.multiple(launcher, load_config=lambda: account.load_config(accounts.config_file(1)), open_window=mock.Mock(),
                                      show_open_window=mock.Mock(return_value=False), wait_while_stopping=mock.Mock(), start_bot=mock.Mock())
        patcher.start()
        self.addCleanup(patcher.stop)
        launcher.start_bot.return_value.poll.return_value = None

    def test_all_accounts_are_started(self):
        with mock.patch.object(launcher, "is_running", side_effect=[False, True]):
            launcher.launch(sleep=lambda s: None)
        self.assertEqual([c.args[0] for c in launcher.start_bot.call_args_list], [1, 2])
        launcher.open_window.assert_called_once_with("http://127.0.0.1:9100/")

    def test_window_shows_the_account_that_runs(self):
        self.write_state(2)
        with mock.patch.object(launcher, "is_running", side_effect=lambda url: "9101" in url):
            launcher.launch(sleep=lambda s: None)
        launcher.start_bot.assert_not_called()
        launcher.open_window.assert_called_once_with("http://127.0.0.1:9101/")


class ProcessTest(Accounts):
    def test_the_process_is_told_its_account(self):
        accounts.create()
        with mock.patch.object(launcher.subprocess, "Popen") as popen:
            launcher.start_bot(2)
        self.assertEqual(popen.call_args.kwargs["env"][paths.ACCOUNT_VARIABLE], "2")
        self.assertEqual(popen.call_args.kwargs["cwd"], paths.account_dir(2))
        self.assertTrue((paths.account_dir(2) / "runtime/bot.log").exists())


if __name__ == "__main__":
    unittest.main()
