import configparser
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import launcher


class LaunchTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = configparser.ConfigParser()
        self.config.read_string("[DEFAULT]\ndashboard = 1\ndashboard_port = 9999\n")
        self.log = Path(folder.name) / "bot.log"
        self.log.write_text("Zeile 1\nModuleNotFoundError: selenium\n", encoding="utf-8")
        self.bot = mock.Mock(poll=mock.Mock(return_value=None))
        patcher = mock.patch.multiple(launcher, load_config=lambda: self.config, LOG_FILE=self.log,
                                      start_bot=mock.Mock(return_value=self.bot), open_window=mock.Mock(), wait_while_stopping=mock.Mock(),
                                      show_open_window=mock.Mock(return_value=False))
        patcher.start()
        self.addCleanup(patcher.stop)
        one = mock.patch.multiple(launcher.accounts, port=lambda n: 9999, sweep=mock.Mock(), slots=lambda: [1], to_start=lambda: [1])
        one.start()
        self.addCleanup(one.stop)

    def launch(self, *running):
        with mock.patch.object(launcher, "is_running", side_effect=running):
            launcher.launch(sleep=lambda seconds: None)

    def test_running_bot_only_gets_its_window_back(self):
        self.launch(True)
        launcher.start_bot.assert_not_called()
        launcher.open_window.assert_called_once_with("http://127.0.0.1:9999/")

    def test_starts_and_waits_for_the_dashboard(self):
        self.launch(False, False, False, True)
        launcher.start_bot.assert_called_once()
        launcher.open_window.assert_called_once()

    def test_failed_start_is_explained(self):
        self.bot.poll.return_value = 1
        with self.assertRaisesRegex(launcher.StartError, "selenium"):
            self.launch(False, False)
        launcher.open_window.assert_not_called()

    def test_dashboard_switched_off(self):
        self.config["DEFAULT"]["dashboard"] = "0"
        with self.assertRaisesRegex(launcher.StartError, "ausgeschaltet"):
            self.launch()

    def test_errors_become_a_message_box(self):
        with mock.patch.object(launcher, "launch", side_effect=launcher.StartError("kaputt")), \
                mock.patch.object(launcher, "show_error") as show:
            launcher.main([])
        show.assert_called_once_with("kaputt")

    def test_self_test_reports_a_browser_that_does_not_start(self):
        bot = mock.Mock(new_browser=mock.Mock(side_effect=ModuleNotFoundError("selenium.webdriver.chrome.webdriver")))
        with mock.patch.dict("sys.modules", main=bot), mock.patch.object(launcher, "check_connection"), \
                self.assertRaises(SystemExit) as end:
            launcher.main(["--selbsttest"])
        self.assertEqual(end.exception.code, 1)
        self.assertIn("chrome.webdriver", self.log.read_text(encoding="utf-8"))

    def test_self_test_reports_missing_certificates_only(self):
        from missionchief import direct_page
        for problem, fails in (("SSLError", True), ("NameResolutionError", False)):
            with mock.patch.object(direct_page.Session, "request", side_effect=direct_page.NeedsChrome(problem)):
                if fails:
                    self.assertRaises(direct_page.NeedsChrome, launcher.check_connection)
                else:
                    launcher.check_connection()

    def test_icon_exists(self):
        self.assertTrue(launcher.ICON_FILE.exists() and launcher.APP_FILE.exists())


if __name__ == "__main__":
    unittest.main()
