import time
import unittest

from missionchief import balance

HOUR = 3600


class BalanceTest(unittest.TestCase):
    def test_today_as_the_game_shows_it(self):
        row = '<tr><td class="text-danger">-109.579</td><td> -1.520.000 </td><td> 1.410.421 </td><td> 29.12.2026 </td></tr>'
        noon = time.mktime((2026, 12, 29, 12, 0, 0, 0, 0, -1))
        self.assertEqual(balance.today(row, noon), {"date": "29.12.2026", "profit": -109579, "earned": 1410421, "spent": 1520000})
        self.assertEqual(balance.today(row, noon + 24 * HOUR)["earned"], 0)  # nothing booked yet
        self.assertIsNone(balance.today("<html>Anmelden</html>", noon))


if __name__ == "__main__":
    unittest.main()
