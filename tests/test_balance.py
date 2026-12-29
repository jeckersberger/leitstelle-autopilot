import tempfile
import time
import unittest
from pathlib import Path

from missionchief import balance

HOUR = 3600
NOW = 1_000_000


class BalanceTest(unittest.TestCase):
    def test_profit_is_the_change_of_the_balance_and_earned_adds_what_was_spent(self):
        samples = [[NOW - 60 * HOUR, 1], [NOW - 24.1 * HOUR, 1000], [NOW - 5 * HOUR, 5000], [NOW, 1500]]
        entries = [{"ts": NOW - HOUR, "kind": "station", "data": {"cost": 4000}},
                   {"ts": NOW - HOUR, "kind": "plan", "data": {"cost": 9999}},  # trial run: not bought
                   {"ts": NOW - 30 * HOUR, "kind": "station", "data": {"cost": 700}}]
        self.assertEqual(balance.profit(samples, entries, now=NOW), {"profit": 500, "earned": 4500, "spent": 4000, "hours": 24})

    def test_shorter_time_while_not_measured_long_enough(self):
        self.assertIsNone(balance.profit([[NOW - 60, 5]], [], now=NOW))
        # a balance from days ago (bot was off) does not count as yesterday's
        result = balance.profit([[NOW - 80 * HOUR, 1], [NOW - 3 * HOUR, 100], [NOW, 90]], [], now=NOW)
        self.assertEqual((result["profit"], round(result["hours"])), (-10, 3))

    def test_current_balance_counts_purchases_since_the_last_sample(self):
        entries = [{"ts": NOW - 60, "kind": "purchase", "data": {"cost": 300}}]
        result = balance.profit([[NOW - 24 * HOUR, 1000], [NOW - 500, 1200]], entries, now=NOW, current=900)
        self.assertEqual((result["profit"], result["earned"], result["spent"]), (-100, 200, 300))

    def test_today_as_the_game_shows_it(self):
        row = '<tr><td class="text-danger">-109.579</td><td> -1.520.000 </td><td> 1.410.421 </td><td> 29.12.2026 </td></tr>'
        noon = time.mktime((2026, 12, 29, 12, 0, 0, 0, 0, -1))
        self.assertEqual(balance.today(row, noon), {"date": "29.12.2026", "profit": -109579, "earned": 1410421, "spent": 1520000})
        self.assertEqual(balance.today(row, noon + 24 * HOUR)["earned"], 0)  # nothing booked yet
        self.assertIsNone(balance.today("<html>Anmelden</html>", noon))

    def test_samples_are_spaced_and_old_ones_dropped(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "balance.json"
            self.assertEqual(balance.read(path), [])
            balance.record(1, now=NOW, path=path)
            balance.record(2, now=NOW + 60, path=path)
            balance.record(3, now=NOW + balance.INTERVAL, path=path)
            self.assertEqual([c for _, c in balance.read(path)], [1, 3])
            balance.record(4, now=NOW + balance.KEEP + 60, path=path)
            self.assertEqual([c for _, c in balance.read(path)], [3, 4])
            path.write_text("kaputt")
            self.assertEqual(balance.read(path), [])


if __name__ == "__main__":
    unittest.main()
