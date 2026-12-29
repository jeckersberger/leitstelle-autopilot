import itertools
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from missionchief import activity, error_report, error_status
from missionchief.version import VERSION

T = 1_000_000


def error(msg, age=100, version=VERSION, **data):
    return {"ts": T - age, "kind": "error", "msg": msg, "data": {**data, "version": version}}


class ErrorStatusTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        error_status.knows.cache_clear()
        for patcher in (mock.patch.object(error_status, "SOLVED_FILE", Path(folder.name) / "solved.json"),
                        mock.patch.object(activity, "LOG_FILE", str(Path(folder.name) / "a.jsonl")), mock.patch("builtins.print")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def view(self, *entries):
        """Entries newest first, like the log."""
        return error_report.view(list(entries), now=T)["errors"]

    def test_unknown_names_are_looked_up(self):
        text = "Das Spiel verlangt etwas, das der Bot noch nicht kennt: {} ({})"
        shown = self.view(error(text.format("Bahnrettungsfahrzeug", "[EVENT] BRENNENDE LOK"), version="2.10.0"),
                          error(text.format("Gibtsnichtwagen", "BRAND (GROSS)"), version="2.10.0"),
                          error(text.format("Personen mit Dekon-P-Ausbildung", "X")),
                          error(text.format("Person mit GW-Messtechnik-Ausbildung", "X")),
                          error(text.format("LNA", "Patient")), error(text.format("Zauberer", "Patient")))
        self.assertEqual({e["msg"].split(": ")[1].split(" (")[0]: e["status"] for e in shown},
                         {"Bahnrettungsfahrzeug": "fixed", "Gibtsnichtwagen": "open", "Zauberer": "open", "LNA": "fixed",
                          "Personen mit Dekon-P-Ausbildung": "fixed", "Person mit GW-Messtechnik-Ausbildung": "open"})
        self.assertEqual(shown[0]["status"], "open")  # what is left comes first

    def test_one_line_for_each_unknown_name(self):
        text = "Das Spiel verlangt etwas, das der Bot noch nicht kennt: {} ({})"
        shown = self.view(error(text.format("TLF-W", "FELDBRAND")), error(text.format("Person mit X-Ausbildung", "A")),
                          error(text.format("TLF-W", "WALDBRAND")), error(text.format("Personen mit X-Ausbildung", "B")))
        self.assertEqual([e["n"] for e in shown], [2, 2])

    def test_version_of_the_repair_stays(self):
        entry = error("Sitzung beendet: weg", version="2.0.0")
        later = {"ts": T - 5, "kind": "alarm", "msg": "BRAND"}
        self.assertEqual(self.view(later, entry)[0]["fixed_in"], VERSION)
        with mock.patch.object(error_status, "VERSION", "99.0.0"):
            self.assertEqual(self.view(later, entry)[0]["fixed_in"], VERSION)
        self.assertEqual(self.view(entry)[0]["status"], "unsure")  # came back without an alarm since
        self.assertEqual(self.view(error("Sitzung beendet: weg"))[0]["status"], "open")

    def test_a_part_must_run_several_times(self):
        clock = itertools.count(time.time())  # the real one may show the same time twice in a row
        patcher = mock.patch("time.time", side_effect=lambda: next(clock))
        patcher.start()
        self.addCleanup(patcher.stop)
        with error_status.step("Fahrzeugkauf 1", "Fahrzeugkauf"):
            raise ValueError("kaputt")
        entry = activity.read_recent()[0]
        self.assertEqual((entry["msg"], entry["data"]["step"]), ("Fahrzeugkauf fehlgeschlagen: kaputt", "Fahrzeugkauf 1"))
        self.assertIn("ValueError", entry["data"]["trace"])
        states = []
        for _ in range(3):
            with error_status.step("Fahrzeugkauf 1", "Fahrzeugkauf"):
                pass
            states.append(error_report.view(activity.read_recent())["errors"][0]["status"])
        self.assertEqual(states, ["open", "open", "fixed"])
        with error_status.step("Fahrzeugkauf 1", "Fahrzeugkauf"):
            raise ValueError("kaputt")
        self.assertEqual(error_report.view(activity.read_recent())["errors"][0]["status"], "open")

    def test_only_the_same_action_counts(self):
        entry = error("Personalwerbung in Wache A: 3 Personen fehlen fehlgeschlagen (HTTP 500)", action="hire")
        other = {"ts": T - 5, "kind": "hire", "msg": "Personalwerbung in Wache B: 3 Personen fehlen"}
        same = {"ts": T - 5, "kind": "hire", "msg": "Personalwerbung in Wache A: 2 Personen fehlen"}
        self.assertEqual(self.view(other, entry)[0]["status"], "open")
        self.assertEqual(self.view(same, entry)[0]["status"], "fixed")

    def test_fixed_errors_are_not_reported(self):
        view = error_report.view([{"ts": T, "kind": "alarm", "msg": "B"}, error("Sitzung beendet: weg"), error("Neu im Spiel: X")], now=T)
        self.assertNotIn("Sitzung", view["text"])
        self.assertIn("Neu im Spiel", view["text"])

    def test_errors_survive_when_the_log_is_shortened(self):
        with mock.patch.object(activity, "MAX_LINES_KEPT", 10):
            activity.log("error", "wichtig")
            for i in range(12):
                activity.log("info", str(i))
            activity.read_recent()
            kinds = [e["kind"] for e in activity.read_recent()]
        self.assertEqual((len(kinds), kinds.count("error")), (6, 1))


if __name__ == "__main__":
    unittest.main()
