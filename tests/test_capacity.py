import unittest
from unittest import mock

from missionchief import capacity, utils
from missionchief.capacity import CapacityNeeds
from tests.test_logic import FakeBox, FakeBrowser

TYPES = {
    0: {"caption": "LF 20", "waterTank": 2000, "foamTank": 150, "pumpCapacity": 2000, "pumpType": "fire",
        "maxPersonnel": 9, "possibleBuildings": [0, 18]},
    23: {"caption": "TLF 16/45", "waterTank": 4500, "foamTank": 750, "pumpCapacity": 1600, "pumpType": "fire",
         "maxPersonnel": 3, "possibleBuildings": [0, 18]},
    3: {"caption": "ELW 1", "maxPersonnel": 3, "possibleBuildings": [0, 18]},
    28: {"caption": "RTW", "maxPersonnel": 2, "possibleBuildings": [2]},
}


class DistanceBox(FakeBox):
    def __init__(self, value, type_id, distance):
        super().__init__(value, type_id)
        self.distance = distance

    def get_attribute(self, name):
        if name == "data-distance":
            return self.distance
        return super().get_attribute(name)


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.needs = CapacityNeeds(TYPES)

    def test_water_with_non_breaking_spaces(self):
        ids, amount, weight = self.needs.parse("Uns fehlt: 6000\xa0l.\xa0Wasser")["Wasser (l)"]
        self.assertEqual(amount, 6000)
        self.assertEqual(ids, [23, 0])  # biggest tank first
        self.assertEqual(weight(23, "1"), 4500)

    def test_pump_capacity_needs_sewage_pumps(self):
        needs = CapacityNeeds({**TYPES, 101: {"caption": "Anh SwPu", "pumpCapacity": 15000, "pumpType": "sewage"}})
        found = needs.parse("Uns fehlt: 2.000\xa0l/min\xa0Pumpenleistung")
        self.assertEqual(list(found), ["Pumpenleistung (l/min)"])
        ids, amount, weight = found["Pumpenleistung (l/min)"]
        self.assertEqual((ids, amount, weight(101, "1")), ([101], 2000, 15000))

    def test_thousands_separator(self):
        self.assertEqual(self.needs.parse("Uns fehlt: 25.600 l. Wasser")["Wasser (l)"][1], 25600)

    def test_personnel_and_water_in_one_text(self):
        result = self.needs.parse("Fehlendes Personal: 37 Feuerwehrleute\nUns fehlt: 11000\xa0l.\xa0Wasser")
        self.assertEqual(result["Feuerwehrleute"][1], 37)
        self.assertNotIn(28, result["Feuerwehrleute"][0])  # RTW is no fire engine
        self.assertEqual(result["Wasser (l)"][1], 11000)

    def test_crew_limit_beats_the_maximum_but_assigned_people_do_not(self):
        capacity.set_crew([{"id": 5, "assigned_personnel_count": 1, "max_personnel_override": 6},
                           {"id": 6, "assigned_personnel_count": 1, "max_personnel_override": None}])
        self.addCleanup(capacity.set_crew, [])
        weight = self.needs.parse("Fehlendes Personal: 9 Feuerwehrleute")["Feuerwehrleute"][2]
        self.assertEqual(weight(0, "5"), 6)
        self.assertEqual(weight(0, "6"), 9)
        self.assertEqual(weight(0, "unknown"), 9)

    def test_care_helpers(self):
        result = self.needs.parse("Fehlendes Personal: 13x Betreuungshelfer, 1x Verpflegungshelfer")
        self.assertEqual(result["Betreuungshelfer"][1], 13)
        self.assertEqual(result["Verpflegungshelfer"][1], 1)

    def test_foam_and_pump(self):
        result = self.needs.parse("Uns fehlt: 150\xa0Sonderlöschmittel | Uns fehlt: 1\xa0Feuerlöschpumpe\xa0(z.\xa0B.\xa0LF)")
        self.assertEqual(result["Sonderlöschmittel (l)"][1], 150)
        self.assertEqual(result["Feuerlöschpumpe"][1], 1)

    def test_ambulances_are_no_firefighters(self):
        ids = CapacityNeeds().parse("Fehlendes Personal: 15 Feuerwehrleute")["Feuerwehrleute"][0]
        self.assertFalse({28, 29, 38, 73, 74, 97, 57, 3} & set(ids))  # RTW, NEF, KTW, ... FwK, ELW 1
        self.assertTrue({0, 1, 9, 30, 36, 90} <= set(ids))            # LF, HLF, LF 16-TS, MTW

    def test_single_firefighter(self):
        self.assertEqual(self.needs.parse("Fehlendes Personal: 1 Feuerwehrmann")["Feuerwehrleute"][1], 1)

    def test_water_rescuers_and_police_officers(self):
        needs = CapacityNeeds()
        ids, amount, weight = needs.parse("Fehlende Fahrzeuge: 1 Boot\nFehlendes Personal: 4 GW-Wasserrettung")["Wasserretter"]
        self.assertEqual((ids, amount, weight(64, "x")), ([64], 4, 6))
        ids, amount, weight = needs.parse("Fehlendes Personal: 1 Polizist")["Polizisten"]
        self.assertEqual((ids, amount, weight(32, "x")), ([32], 1, 2))
        self.assertEqual(needs.parse("Fehlendes Personal: 20 Polizisten")["Polizisten"][0], [32, 50])

    def test_thw_and_rescue_people(self):
        needs = CapacityNeeds()
        ids, amount, weight = needs.parse("Fehlendes Personal: 23 THW-Einsatzkräfte")["THW-Kräfte"]
        self.assertEqual((ids[0], amount, weight(39, "x")), (39, 23, 9))
        result = needs.parse("Fehlendes Personal: 1.040 Rettungsdienstler, 2x Reiterstaffel, 1 Einsatzleiter 2")
        self.assertEqual({k: v[1] for k, v in result.items()}, {"Rettungskräfte": 1040, "Reiter": 2, "Einsatzleiter": 1})
        # the same words as vehicles are no personnel
        self.assertEqual(needs.parse("Fehlende Fahrzeuge: 1 THW-Einsatzleitung (MTW-TZ)"), {})

    def test_dekon_p_people_come_with_their_vehicle(self):
        needs = CapacityNeeds({**TYPES, 53: {"caption": "Dekon-P", "staff": {"min": 1, "max": 6}}})
        people = "Fehlendes Personal: 6 Personen mit Dekon-P-Ausbildung"
        ids, amount, weight = needs.parse(people)["Dekon-P-Personal"]
        self.assertEqual((ids, amount, weight(53, "1")), ([53], 6, 6))
        # the missing vehicle is sent anyway, a second one would be too many
        self.assertEqual(needs.parse("Fehlende Fahrzeuge: 1 Dekon-P " + people), {})
        self.assertEqual(needs.parse(people + " Fehlende Fahrzeuge: 1 ELW 1, 1 Dekon-P"), {})

    def test_missing_water_rescue_vehicle_is_no_personnel(self):
        self.assertEqual(CapacityNeeds().parse("Fehlende Fahrzeuge: 1 GW-Wasserrettung"), {})

    def test_plain_vehicle_text_gives_nothing(self):
        self.assertEqual(self.needs.parse("Fehlende Fahrzeuge: 2 FuStW"), {})


@mock.patch.object(utils.EC, "element_to_be_clickable", lambda el: (lambda driver: el))
class DispatchCapacityTest(unittest.TestCase):
    @mock.patch.dict(utils._claims, clear=True)
    def test_nearest_vehicles_until_the_water_is_covered(self):
        far_tlf = DistanceBox("1", 23, "12,5")
        near_lf = DistanceBox("2", 0, "1,0")
        near_tlf = DistanceBox("3", 23, "3,0")
        browser = FakeBrowser([far_tlf, near_lf, near_tlf])
        need = CapacityNeeds(TYPES).parse("Uns fehlt: 6000 l. Wasser")
        sent = utils.dispatch(browser, need)
        self.assertEqual(sent["Wasser (l)"], 6500)  # LF 2000 + near TLF 4500
        self.assertTrue(near_lf.selected and near_tlf.selected)
        self.assertFalse(far_tlf.selected)
        self.assertEqual(browser.alarm_clicks, 1)

    @mock.patch.dict(utils._claims, clear=True)
    def test_mixed_with_normal_vehicle_need(self):
        browser = FakeBrowser([DistanceBox("1", 0, "1"), DistanceBox("2", 3, "1")])
        wanted = {"ELW 1": ([3], 1), **CapacityNeeds(TYPES).parse("Uns fehlt: 1000 l. Wasser")}
        sent = utils.dispatch(browser, wanted)
        self.assertEqual(sent, {"ELW 1": 1, "Wasser (l)": 2000})

    @mock.patch.dict(utils._claims, clear=True)
    def test_one_engine_covers_vehicle_water_and_crew(self):
        first, second = DistanceBox("1", 0, "1"), DistanceBox("2", 0, "2")
        browser = FakeBrowser([first, second])
        wanted = {"LF": ([0], 1), **CapacityNeeds(TYPES).parse(
            "Fehlendes Personal: 5 Feuerwehrleute Uns fehlt: 1000 l. Wasser")}
        self.assertIn("Feuerwehrleute", wanted)
        utils.dispatch(browser, wanted)
        self.assertTrue(first.selected)
        self.assertFalse(second.selected)


if __name__ == "__main__":
    unittest.main()
