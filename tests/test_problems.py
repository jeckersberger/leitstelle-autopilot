"""Trouble the bot survives becomes an error of the dashboard, and the report explains it."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from missionchief import activity, error_report, error_status, problems


def mistake():
    return None.execute_script


class ProblemsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for store in (problems._last, problems._hidden, problems._row, problems._success):
            store.clear()
        error_report._login.cache_clear()
        self.addCleanup(error_report._login.cache_clear)
        for patcher in (mock.patch.object(error_status, "SOLVED_FILE", self.folder / "solved.json"),
                        mock.patch.object(activity, "LOG_FILE", str(self.folder / "a.jsonl")),
                        mock.patch.object(activity, "BOT_LOG", self.folder / "bot.log"), mock.patch("builtins.print"),
                        mock.patch.object(error_report.account, "stored", return_value=("Spielername", "geheim123"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def catch(self, what="Einsatz bearbeiten", error=None, **data):
        try:
            if error:
                raise error
            mistake()
        except Exception as e:
            problems.caught(what, e, **data)

    def errors(self):
        return error_report.view(activity.read_recent(100))["errors"]

    def test_a_mistake_is_written_once_and_counted(self):
        for mission in "123":
            self.catch(step=False, mission=mission)
        self.assertEqual(len(activity.read_recent()), 1)
        with mock.patch.object(problems.time, "time", return_value=problems.time.time() + problems.REPEAT + 1):
            self.catch(step=False, mission="4")
        self.assertEqual([e["n"] for e in self.errors()], [4])

    def test_bad_connection_counts_only_in_a_row(self):
        for _ in range(4):
            self.catch("Sprechwünsche", TimeoutError("weg"))
            self.catch("Sprechwünsche", TimeoutError("weg"))
            problems.worked("Sprechwünsche")
        self.assertEqual(self.errors(), [])
        for _ in range(3):
            self.catch("Sprechwünsche", TimeoutError("weg"))
        self.assertIn("Verbindung", self.errors()[0]["cause"])

    def test_report_names_the_place_and_what_was_before_but_nothing_private(self):
        (self.folder / "bot.log").write_text("alt\n --- BRAND (77)\nLogin spielername mit geheim123\n", encoding="utf-8")
        self.catch(step=False, mission="77", title="BRAND")
        error = self.errors()[0]
        self.assertIn("AttributeError", error["cause"])
        for part in (error["code"], "- Einsatz: BRAND (77)", "--- BRAND (77)", "Login *** mit ***"):
            self.assertIn(part, error["text"])
        for secret in ("geheim123", "spielername"):
            self.assertNotIn(secret, json.dumps(error).lower())
        self.assertTrue(error["known"].endswith("q=" + error["code"]))

    def test_code_is_the_same_on_other_computers_and_in_other_versions(self):
        def code(path, line):
            return error_report.code({"msg": "x", "data": {}, "trace": f'Traceback\n  File "{path}", line {line}, in process\n    x()\n'
                                                                        "AttributeError: 'NoneType' object has no attribute 'a'\n"})
        here = code("C:\\Users\\A\\AppData\\missionchief\\mission.py", 10)
        self.assertEqual(here, code("/home/b/missionchief/mission.py", 99))
        self.assertNotEqual(here, code("/home/b/missionchief/workers.py", 99))

    def test_stuck_mission_is_reported_after_two_hours(self):
        m = SimpleNamespace(id="5", title="", list_name="Kellerbrand, Weg 1", type_id="9", last_status="done", list_missing="", list_patients="")
        stuck = problems.Stuck()
        stuck.check([m], now=0)
        stuck.check([m], now=problems.STUCK_AFTER - 1)
        self.assertEqual(self.errors(), [])
        stuck.check([], now=problems.STUCK_AFTER)  # it went on, so the time starts again
        stuck.check([m], now=problems.STUCK_AFTER + 1)
        self.assertEqual(self.errors(), [])
        stuck.check([m], now=3 * problems.STUCK_AFTER)
        self.assertIn("Kellerbrand", self.errors()[0]["msg"])
        self.assertIn("- Einsatztyp: 9", self.errors()[0]["text"])

    def test_background_threads_do_not_end_unnoticed(self):
        with mock.patch.object(threading, "excepthook"), mock.patch.object(problems.sys, "excepthook"):
            problems.install()
            thread = threading.Thread(target=mistake, name="update")
            thread.start()
            thread.join()
        self.assertIn("Hintergrundaufgabe update", self.errors()[0]["msg"])


if __name__ == "__main__":
    unittest.main()
