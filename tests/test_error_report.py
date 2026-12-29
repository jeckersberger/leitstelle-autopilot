import json
import os
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from missionchief import activity, error_report, error_status

NOW = 1_000_000


def error(age, msg, **data):
    return {"ts": NOW - age, "kind": "error", "msg": msg, "data": data}


class ErrorReportTest(unittest.TestCase):
    def test_equal_errors_once_only_errors_and_only_the_last_day(self):
        found = error_report.collect([
            error(10, "Sitzung beendet: weg - neuer Versuch in 60 s"), {"ts": NOW - 20, "kind": "alarm", "msg": "x"},
            error(30, "Sitzung beendet: weg - neuer Versuch in 30 s"), error(40, "TLF-W", mission="7"),
            error(90000, "alt")], hours=24, now=NOW)
        self.assertEqual([(e["n"], e["mission"]) for e in found], [(2, None), (1, "7")])

    def test_nothing_private(self):
        text = error_report.view([error(1, "Konto max.muster@example.org", trace=(
            'File "C:\\Users\\Max Muster\\AppData\\bot.py", line 3\nFile "/home/max/bot.py"\n'
            "url=https://x.de?mail=max%40example.org"))], now=NOW)
        for part in (text["text"], text["url"], json.dumps(text["errors"])):
            self.assertNotIn("uster", part)
            self.assertNotIn("max", part.lower())
        self.assertIn("line 3", text["text"])

    def test_long_reports_fit_into_the_address(self):
        errors = error_report.collect([error(i, f"Fehler ä{i} " + "ü" * 400) for i in range(40)], now=NOW)
        url = error_report.issue_url(errors)
        self.assertLessEqual(len(url), error_report.MAX_URL)
        fields = parse_qs(urlparse(url).query)
        self.assertEqual(fields["title"], ["40 Fehlermeldungen"])
        self.assertIn("Strg+V", fields["body"][0])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = unittest.mock.patch.object(error_status, "SOLVED_FILE", Path(folder.name) / "solved.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_errors(self):
        self.assertEqual(error_report.view([], now=NOW), {"errors": [], "text": "", "url": None})

    def test_an_error_knows_where_it_happened(self):
        with tempfile.TemporaryDirectory() as folder, \
                unittest.mock.patch.object(activity, "LOG_FILE", os.path.join(folder, "a.jsonl")):
            try:
                raise ValueError("kaputt")
            except ValueError as e:
                entry = activity.log("error", f"Ausbau fehlgeschlagen: {e}")
                self.assertNotIn("data", activity.log("info", "nur Info"))
            self.assertIn("test_error_report.py", entry["data"]["trace"])
            self.assertNotIn("trace", activity.log("error", "ohne Ausnahme")["data"])


if __name__ == "__main__":
    unittest.main()
