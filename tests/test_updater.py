"""Runs the updater against real throw-away git repositories (no network)."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

from missionchief import activity, notify, updater


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                    *args], cwd=folder, check=True, capture_output=True)


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.github, self.local = Path(folder.name) / "github", Path(folder.name) / "local"
        self.github.mkdir()
        git(self.github, "init", "-q", "-b", "main")
        self.publish("main.py", "VERSION = 1\n", "Erste Version")
        git(folder.name, "clone", "-q", str(self.github), str(self.local))
        fresh = {"checked": None, "available": False, "changes": [], "count": 0, "target": None,
                 "version": "2.0.0", "new_version": None, "blocked": None, "error": None}
        for patcher in (mock.patch.object(updater, "ROOT", self.local), mock.patch.dict(updater._status, fresh),
                        mock.patch.object(updater, "NOTIFIED_FILE", Path(folder.name) / "notified.txt"),
                        mock.patch.object(updater, "VERSION", "2.0.0"), mock.patch.object(activity, "log")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(updater.restart_requested.clear)
        show = mock.patch.object(updater.notify, "show")
        self.show = show.start()
        self.addCleanup(show.stop)

    def publish(self, name, text, message):
        (self.github / name).parent.mkdir(exist_ok=True)
        (self.github / name).write_text(text)
        git(self.github, "add", ".")
        git(self.github, "commit", "-q", "-m", message)

    def code(self):
        return (self.local / "main.py").read_text().strip()

    def test_up_to_date(self):
        status = updater.check()
        self.assertEqual((status["available"], status["error"]), (False, None))

    def test_check_only_reports_and_install_updates(self):
        self.publish("main.py", "VERSION = 2\n", "Zweite Version")
        status = updater.check()
        self.assertEqual((status["count"], status["changes"], status["blocked"]), (1, ["Zweite Version"], None))
        self.assertEqual(self.code(), "VERSION = 1")
        self.assertTrue(updater.install(status["target"])["restarting"])
        self.assertEqual(self.code(), "VERSION = 2")

    def test_new_version_is_announced_once(self):
        self.publish("main.py", "VERSION = 2\n", "Ohne neue Nummer")
        self.assertIsNone(updater.check()["new_version"])
        self.show.assert_not_called()
        self.publish("missionchief/version.py", 'VERSION = "2.1.0"\n', "Version 2.1.0")
        self.assertEqual(updater.check("http://127.0.0.1:1/")["new_version"], "2.1.0")
        updater.check()
        self.show.assert_called_once()
        self.assertIn("2.1.0", self.show.call_args.args[0])

    def test_notification_text_cannot_break_the_xml(self):
        xml = notify.toast_xml("A & <b>", 'x"y', 'http://127.0.0.1/?a=1&b="2"')
        self.assertEqual([t.text for t in ElementTree.fromstring(xml).iter("text")], ["A & <b>", 'x"y'])

    def test_installs_only_the_version_that_was_shown(self):
        self.publish("main.py", "VERSION = 2\n", "Zweite Version")
        updater.check()
        with self.assertRaises(updater.UpdateError):
            updater.install("0" * 40)
        self.assertEqual(self.code(), "VERSION = 1")

    def test_own_changes_are_kept(self):
        self.publish("main.py", "VERSION = 2\n", "Zweite Version")
        (self.local / "main.py").write_text("EIGENES = 1\n")
        status = updater.check()
        self.assertIn("nicht gespeicherte", status["blocked"])
        with self.assertRaises(updater.UpdateError):
            updater.install(status["target"])
        self.assertEqual(self.code(), "EIGENES = 1")

    def test_own_commits_are_kept(self):
        git(self.local, "commit", "-q", "--allow-empty", "-m", "Eigener Commit")
        self.publish("main.py", "VERSION = 2\n", "Zweite Version")
        self.assertIn("eigene Commits", updater.check()["blocked"])

    def test_broken_version_is_taken_back(self):
        self.publish("main.py", "das ist kein Python\n", "Kaputt")
        status = updater.check()
        with self.assertRaises(updater.UpdateError):
            updater.install(status["target"])
        self.assertEqual(self.code(), "VERSION = 1")
        self.assertFalse(updater.restart_requested.is_set())

    def test_github_not_reachable(self):
        git(self.local, "remote", "set-url", "origin", str(self.github / "weg"))
        self.assertTrue(updater.check()["error"])


if __name__ == "__main__":
    unittest.main()
