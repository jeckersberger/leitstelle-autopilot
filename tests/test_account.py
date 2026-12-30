import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import account, activity, control
from missionchief.session import LoginRejected

CONFIG = "[DEFAULT]\nemail = alt@example.org\npassword = altes\n# Kommentar\nserver = de\n"


class AccountTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.config = self.folder / "config.ini"
        self.config.write_text(CONFIG, encoding="utf-8")
        for patcher in (mock.patch.multiple(account, CONFIG_FILE=self.config, RUNTIME_DIR=self.folder, _pending=None,
                                            _error=None, _refused=False, _active=True),
                        mock.patch.object(control, "CONTROL_FILE", str(self.folder / "control.json")),
                        mock.patch.object(activity, "log"), mock.patch.object(activity, "set_state")):
            patcher.start()
            self.addCleanup(patcher.stop)
        account.changed.clear()
        self.addCleanup(account.changed.clear)

    def play(self, *steps):
        """Runs account.run; every step is called with the credentials of one session."""
        steps, used = list(steps), []

        def session(email, password):
            used.append((email, password))
            steps.pop(0)((email, password))
        account.run(session, stop=lambda: not steps)
        return used

    @staticmethod
    def refuse(credentials):
        raise LoginRejected("E-Mail oder Passwort stimmt nicht.")

    def test_first_start_creates_the_file_and_asks(self):
        self.config.unlink()
        self.assertEqual(account.status(), {"state": "needed", "error": None, "account": None})
        account.submit("neu@example.org", "geheim")
        self.assertEqual(account.status()["state"], "checking")
        self.assertEqual(self.play(account.accepted), [("neu@example.org", "geheim")])
        self.assertEqual(account.stored(), ("neu@example.org", "geheim"))
        self.assertEqual(account.status()["state"], "ok")

    def test_only_the_two_lines_change_and_special_characters_survive(self):
        password = r"50%\1 =#;ä"
        account.submit(" alt@example.org ", password)
        self.play(account.accepted)
        self.assertEqual(account.stored(), ("alt@example.org", password))
        self.assertIn("# Kommentar\nserver = de\n", self.config.read_text(encoding="utf-8"))

    def test_refused_change_keeps_the_old_account(self):
        def change(credentials):
            account.submit("neu@example.org", "falsch")

        def old_again(credentials):
            status = account.status()
            self.assertEqual((status["state"], status["error"]), ("ok", "E-Mail oder Passwort stimmt nicht."))
        used = self.play(change, self.refuse, old_again)
        self.assertEqual([u[0] for u in used], ["alt@example.org", "neu@example.org", "alt@example.org"])
        self.assertEqual(self.config.read_text(encoding="utf-8"), CONFIG)

    def test_other_account_starts_with_its_own_measurements_and_only_plans(self):
        (self.folder / "shortages.json").write_text("{}")
        control.update({"dry_run": False})
        account.submit("neu@example.org", "geheim")
        self.play(account.accepted)
        self.assertFalse((self.folder / "shortages.json").exists())
        self.assertEqual(len(list(self.folder.glob("konto_alt_*/shortages.json"))), 1)
        self.assertTrue(control.read()["dry_run"])

    def test_same_account_with_new_password_keeps_everything(self):
        (self.folder / "shortages.json").write_text("{}")
        account.refuse_stored("abgelehnt")
        self.assertEqual(account.status()["state"], "needed")
        account.submit("Alt@example.org", "neues")
        self.play(account.accepted)
        self.assertTrue((self.folder / "shortages.json").exists())
        self.assertEqual(account.status()["state"], "ok")

    def test_player_name_instead_of_the_email_is_the_same_account(self):
        (self.folder / "shortages.json").write_text("{}")
        account.accepted(("alt@example.org", "altes"), 77)  # a normal start remembers the player
        account.submit("Florian Alt", "altes")
        self.play(lambda credentials: account.accepted(credentials, 77))
        self.assertTrue((self.folder / "shortages.json").exists())
        self.assertEqual((account.stored()[0], account.status()["account"]), ("Florian Alt", "F•••"))
        account.submit("Jemand", "x")
        self.play(lambda credentials: account.accepted(credentials, 78))
        self.assertFalse((self.folder / "shortages.json").exists())

    def test_a_player_who_already_has_a_bot_is_refused(self):
        with mock.patch.object(account.accounts, "slots", return_value=[1, 2]), mock.patch.object(account, "stored", return_value=None), \
                mock.patch.object(account, "_player", side_effect=lambda n: {2: 77}.get(n)):
            account.accepted(("alt@example.org", "altes"), 77)  # the first account goes on, the second one gives way
            account.submit("Florian Alt", "altes")
            with self.assertRaisesRegex(LoginRejected, "Account 2"):
                account.accepted(("Florian Alt", "altes"), 77)

    def test_stored_credentials_refused_is_left_to_the_supervisor(self):
        with self.assertRaises(LoginRejected):
            self.play(self.refuse)

    def test_bad_input(self):
        for email, password in (("", "x"), ("a@b.c", ""), ("a@b.c", "x\ny"), ("a@b.c", " x"), (None, "x"), ("a" * 201, "x")):
            with self.assertRaises(ValueError):
                account.submit(email, password)
        with mock.patch.object(account, "_active", False), self.assertRaises(ValueError):
            account.submit("a@b.c", "x")

    def test_status_never_contains_the_password(self):
        account.submit("neu@example.org", "geheim")
        self.assertNotIn("geheim", str(account.status()))
        self.assertEqual(account.status()["account"], "n•••@example.org")


if __name__ == "__main__":
    unittest.main()
