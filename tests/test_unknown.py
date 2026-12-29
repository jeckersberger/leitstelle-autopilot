import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import alerts, unknown
from missionchief.vehicle_manager import VehicleManager


class UnknownTest(unittest.TestCase):
    def setUp(self):
        for patcher in (mock.patch.object(unknown, "_reported", set()), mock.patch("builtins.print")):
            patcher.start()
            self.addCleanup(patcher.stop)
        log = mock.patch.object(unknown.activity, "log")
        self.log = log.start()
        self.addCleanup(log.stop)

    def missing(self, text):
        return unknown.in_missing_text(text, VehicleManager().getID)

    def test_real_texts_the_bot_understands(self):
        for text in ("Fehlende Fahrzeuge: 1\xa0Drehleiter\xa0(DLK\xa023), 5\xa0GW-Atemschutz, 1\xa0ELW\xa02, 4\xa0Schlauchwagen\xa0(GW-L2\xa0Wasser\xa0oder\xa0SW)",
                     "Fehlende Fahrzeuge: 3\xa0Wasserwerfer\nFehlendes Personal: 23 THW-Einsatzkräfte, 6 Personen mit Dekon-P-Ausbildung, 1 Einsatzleiter 2 und 4 Polizisten",
                     "Uns fehlt: 8500\xa0l.\xa0Wasser\nUns fehlt: 2.000\xa0l/min\xa0Pumpenleistung", "Uns fehlt: 1\xa0Feuerlöschpumpe\xa0(z.\xa0B.\xa0LF)",
                     "Gefangene sollen abtransportiert werden: 3", "", None):
            self.assertEqual(self.missing(text), [], text)

    def test_everything_new_is_found(self):
        text = ("Fehlende Fahrzeuge: 1 Raumschiff, 2 RTW\nFehlendes Personal: 4x Höhlenretter und 2 Polizisten\n"
                "Uns fehlt: 300 kg Streusalz\nBenötigte Genehmigung vom Bürgermeister")
        self.assertEqual(self.missing(text), ["Raumschiff", "Höhlenretter", "kg Streusalz", "Benötigte Genehmigung vom Bürgermeister"])

    def test_patients(self):
        counts = alerts.parse_patient_alert("Wir benötigen: NEF, LNA, Zahnarzt", {})
        self.assertEqual(counts, {"NEF": 1, "KdoW-LNA": 1})
        self.log.assert_called_once()
        self.assertIn("Zahnarzt", self.log.call_args.args[1])

    def test_each_name_is_reported_once_as_an_error(self):
        unknown.report(["Raumschiff"], "BRAND", mission="1")
        unknown.report(["Raumschiff"], "UNFALL", mission="2")
        self.log.assert_called_once()
        self.assertEqual(self.log.call_args.args[0], "error")


class BuildingsTest(unittest.TestCase):
    def test_new_kinds_after_the_first_list(self):
        def answer(*captions, extensions=()):
            data = {str(i): {"caption": c, "extensions": [{"caption": e} for e in extensions] + [None]} for i, c in enumerate(captions)}
            return mock.patch.object(unknown.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(data).encode()))
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(unknown.activity, "log") as log, mock.patch("builtins.print"):
            path = Path(folder) / "catalog.json"
            with answer("Feuerwache"):
                self.assertEqual(unknown.check_buildings(path, now=1e6), [])  # everything is new: nothing to report
            with answer("Feuerwache", "Raumhafen", extensions=["Sauna"]):
                self.assertEqual(unknown.check_buildings(path, now=1e6 + 60), [])  # asked once a day only
                self.assertEqual(unknown.check_buildings(path, now=1e6 + 90000), ["Raumhafen", "Sauna (Feuerwache)", "Sauna (Raumhafen)"])
            self.assertEqual(log.call_count, 3)
            with mock.patch.object(unknown.urllib.request, "urlopen", side_effect=OSError("weg")):
                self.assertEqual(unknown.check_buildings(path, now=1e6 + 200000), [])


if __name__ == "__main__":
    unittest.main()
