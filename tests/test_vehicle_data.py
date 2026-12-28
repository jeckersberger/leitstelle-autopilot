import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import vehicle_data


def vehicle(name):
    return {"caption": name, "credits": 5000, "staff": {"max": 2}, "possibleBuildings": [2]}


class VehicleDataTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        shipped, self.fetched = Path(folder.name) / "shipped.json", Path(folder.name) / "fetched.json"
        shipped.write_text(json.dumps({"0": vehicle("LF"), "1": vehicle("RTW")}), encoding="utf-8")
        patcher = mock.patch.multiple(vehicle_data, VEHICLES_FILE=shipped, CURRENT_VEHICLES_FILE=self.fetched)
        patcher.start()
        self.addCleanup(patcher.stop)

    def refresh(self, answer):
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(answer).encode())) as self.request:
            return vehicle_data.refresh()

    def test_new_vehicle_is_used_and_asked_for_once_a_week(self):
        new = {"0": vehicle("LF"), "1": vehicle("RTW"), "2": vehicle("Drohne")}
        self.assertEqual(self.refresh(new), ["Drohne"])
        self.assertEqual(vehicle_data.load()["2"]["caption"], "Drohne")
        self.assertEqual(self.refresh(new), [])
        self.request.assert_not_called()

    def test_unusable_answers_change_nothing(self):
        for answer in ([], {}, {"0": vehicle("LF")}, {"0": {}, "1": {}}, {"0": vehicle("LF"), "1": vehicle("RTW"), "x": vehicle("?")}):
            self.assertEqual(self.refresh(answer), [])
        self.assertFalse(self.fetched.exists())
        with mock.patch("urllib.request.urlopen", side_effect=OSError):
            self.assertEqual(vehicle_data.refresh(), [])
        self.assertEqual(len(vehicle_data.load()), 2)


if __name__ == "__main__":
    unittest.main()
