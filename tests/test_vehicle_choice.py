import unittest
from unittest import mock

from missionchief import utils, vehicle_choice
from missionchief.vehicle_manager import VehicleManager
from tests.test_logic import FakeBox, FakeBrowser

LF, HLF, TLF, GTLF, NEF, RTH = 0, 30, 23, 121, 29, 31


class Browser(FakeBrowser):
    """The boxes know their distance; the page is asked for all of them at once."""
    def execute_script(self, script, element):
        if isinstance(element, list):
            return [[str(b.type_id), b.km] for b in element]
        return super().execute_script(script, element)


def box(value, type_id, km):
    result = FakeBox(value, type_id)
    result.km = km
    return result


class ChoiceTest(unittest.TestCase):
    def setUp(self):
        for patcher in (mock.patch.object(utils, "_claims", {}), mock.patch.object(utils, "WebDriverWait"), mock.patch.object(utils, "wait_until")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def sent(self, name, amount, *boxes):
        utils.dispatch(Browser(list(boxes)), {name: (VehicleManager().getID(name), amount)})
        return {b.value for b in boxes if b.selected}

    def test_near_hlf_goes_instead_of_a_far_lf(self):
        self.assertEqual(self.sent("Löschfahrzeug", 1, box("a", LF, "17,4"), box("b", HLF, "0,9")), {"b"})

    def test_lf_goes_when_both_are_about_as_near(self):
        self.assertEqual(self.sent("Löschfahrzeug", 1, box("a", LF, "3,8"), box("b", HLF, "2.4")), {"a"})

    def test_tankers_stay_for_missions_that_need_water(self):
        self.assertEqual(self.sent("Löschfahrzeuge (LF)", 2, box("a", HLF, "5"), box("b", TLF, "4"), box("c", GTLF, "0"), box("d", LF, "8")), {"a", "d"})

    def test_helicopter_only_when_the_nef_is_much_further_away(self):
        self.assertEqual(self.sent("NEF", 1, box("a", NEF, "12"), box("b", RTH, "1")), {"a"})
        self.assertEqual(self.sent("NEF", 1, box("a", NEF, "24"), box("b", RTH, "3")), {"b"})
        self.assertIsNone(vehicle_choice.extra_km([LF]))

    def test_unknown_distances_keep_the_old_order(self):
        self.assertEqual(self.sent("Löschfahrzeug", 1, box("b", HLF, None), box("a", LF, None)), {"a"})

    def test_helicopters_are_bought_with_a_winch(self):
        self.assertEqual(vehicle_choice.to_buy(VehicleManager().getID("RTH"))[0], 157)
        self.assertEqual(vehicle_choice.to_buy(VehicleManager().getID("Polizeihubschrauber"))[0], 156)

    def test_best_type_to_buy_comes_first(self):
        first = {name: vehicle_choice.to_buy(VehicleManager().getID(name)) for name in
                 ("Schlauchwagen", "Löschfahrzeug", "Rüstwagen oder HLF", "TLF-W", "Gefangenentransport", "NEF", "RTW")}
        self.assertEqual(first, {"Schlauchwagen": [11, 13], "Löschfahrzeug": [0, 89, 23], "Rüstwagen oder HLF": [30, 4], "TLF-W": [188, 187],
                                 "Gefangenentransport": [32, 52], "NEF": [29], "RTW": [28]})
        self.assertEqual((vehicle_choice.to_buy([14]), vehicle_choice.to_buy([14, 13])), ([14], [13]))

    def test_every_type_is_known(self):
        known = {int(i) for i in VehicleManager().dataSortByID}
        self.assertLessEqual({i for family in vehicle_choice.FAMILIES for i in family}, known)
        self.assertLessEqual({i for types in vehicle_choice.TO_BUY.values() for i in types}, known)

    def test_ktw_goes_where_it_is_enough(self):
        self.assertEqual(self.sent("RTW oder KTW", 1, box("a", 28, "3"), box("b", 38, "4")), {"b"})


if __name__ == "__main__":
    unittest.main()
