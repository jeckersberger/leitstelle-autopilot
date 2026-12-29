import tempfile
import unittest
from pathlib import Path

from missionchief.own_use import ENOUGH_HOURS, KEEP_HOURS, OwnUse, at_missions, read

HOUR = 3600
NOW = 500_000 * HOUR


class OwnUseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "own_use.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_counts_only_the_given_missions(self):
        vehicles = [{"vehicle_type": 1, "target_type": "mission", "target_id": 7},
                    {"vehicle_type": 1, "target_type": "mission", "target_id": 8},
                    {"vehicle_type": 1, "target_type": "hospital", "target_id": 7}, {"vehicle_type": 1}]
        self.assertEqual(at_missions(vehicles, {"7"}), {1: 1})

    def test_peak_per_hour_survives_a_restart(self):
        use = OwnUse(self.path)
        for used in ({1: 2}, {1: 1, 5: 1}, {}):
            use.record(used, NOW)
        self.assertEqual(read(self.path), {NOW // HOUR: {1: 2, 5: 1}})

    def test_trusted_only_after_enough_hours_and_old_ones_expire(self):
        use = OwnUse(self.path)
        for hour in range(ENOUGH_HOURS):
            self.assertIsNone(use.peaks(NOW + hour * HOUR))
            use.record({1: 9} if hour == 0 else {}, NOW + hour * HOUR)
        self.assertEqual(use.peaks(NOW + (ENOUGH_HOURS - 1) * HOUR), {1: 9})
        for hour in range(ENOUGH_HOURS, KEEP_HOURS + 1):
            use.record({1: 1}, NOW + hour * HOUR)
        self.assertEqual(OwnUse(self.path).peaks(NOW + KEEP_HOURS * HOUR), {1: 1})

    def test_broken_file(self):
        self.path.write_text("[kaputt")
        self.assertEqual(read(self.path), {})


if __name__ == "__main__":
    unittest.main()
