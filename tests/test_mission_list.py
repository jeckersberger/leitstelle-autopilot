"""The list of open missions from the data of the game's map."""
import json
import unittest
from unittest import mock

from missionchief import mission_list
from missionchief.mission_manager import MissionManager


def mission(number, **more):
    return json.dumps({"id": number, "mtid": 5, "sw": False, "sw_start_in": -1, "sw_start_date": None, "latitude": 49.1, "longitude": 11.2,
                       "vehicle_state": 0, "caption": "Brand", "address": "Hauptstraße 1", "missing_text": None, "user_id": 1, **more})


def script(*missions, rest=""):
    return "function loadMissions() { const mList = [" + "".join(m + "," for m in missions) + "];\n massMissionMarkerAdd(mList)\n" + rest + "}"


class MissionListTest(unittest.TestCase):
    def test_reads_everything_the_bot_uses(self):
        source = script(
            mission(1, vehicle_state=1, missing_text=json.dumps({"vehicles": "1 ELW 1], [", "personnel": "", "other": "2400 l. Wasser"})),
            mission(2, mtid=None, caption="Brand &quot;groß&quot;", address=None),
            mission(3, sw=True, sw_start_in=60, sw_start_date="1798739800533"), mission(4, sw=True, sw_start_date="1798739800533"),
            rest='patientMarkerAdd({"missing_text":"Wir benötigen: NEF","name":"Eva","mission_id":1});patientMarkerAdd({"missing_text":null,'
                 '"name":"Max","mission_id":1}); patientMarkerAddCombined({"count":13,"mission_id":2,"untouched":0,"errors":{"Wir benötigen: RTW":5}})'
                 '\nmissionInvolved(1, true); missionInvolved(2, false);')
        first, second, planned, begun = mission_list.read(source, alliance=False)
        self.assertEqual(first, {"href": "https://www.leitstellenspiel.de/missions/1", "type_id": "5", "position": [49.1, 11.2], "alliance": False,
                                 "planned": False, "joined": True, "starts": None, "name": "Brand, Hauptstraße 1", "state": "yellow",
                                 "missing": "Fehlende Fahrzeuge: 1 ELW 1], [\nUns fehlt: 2400 l. Wasser", "patients": "Eva\nWir benötigen: NEF\nMax"})
        self.assertEqual((second["type_id"], second["name"], second["joined"], second["patients"]),
                         (None, 'Brand "groß"', False, "13 Patienten\n5x Wir benötigen: RTW"))
        self.assertEqual((planned["planned"], planned["starts"], begun["starts"]), (True, 1798739800.533, None))

    def test_no_missions_is_not_an_error_but_a_login_page_is(self):
        self.assertEqual(mission_list.read(script(), True), [])
        for wrong in ("<html>Anmelden</html>", "const mList = [" + mission(1) + ", kaputt];"):
            self.assertRaises(ValueError, mission_list.read, wrong, True)

    def manager(self, *answers):
        api = mock.Mock(**{"get_html.side_effect": list(answers)})
        browser = mock.Mock(**{"execute_script.side_effect": lambda js, *a:
                                [{"href": "https://x/missions/9", "state": "red"}] if "map(" in js else "complete"})
        manager = MissionManager(browser, api)
        with mock.patch("missionchief.mission_manager.activity"):
            manager.build_missions()
        return manager

    def test_all_missions_are_found_although_the_page_shows_only_one(self):
        manager = self.manager(script(*map(mission, range(1, 41))), script(mission(50)))
        self.assertEqual(len(manager.missions), 41)
        self.assertTrue(manager.missions["50"].alliance)
        manager.browser.get.reset_mock()
        manager.api.get_html.side_effect = [script(mission(1)), script()]
        with mock.patch("missionchief.mission_manager.activity"):
            manager.build_missions()
        self.assertEqual(list(manager.missions), ["1"])
        manager.browser.get.assert_not_called()  # the page itself is not needed every time

    def test_without_missions_the_page_is_loaded_for_the_login_check(self):
        manager = self.manager(script(), script())
        manager.browser.get.reset_mock()
        manager.api.get_html.side_effect = [script()] * 4
        with mock.patch("missionchief.mission_manager.activity"):
            manager.build_missions()
        self.assertEqual(manager.missions, {})
        manager.browser.get.assert_called_once()

    def test_the_shown_list_is_the_way_out(self):
        self.assertEqual(list(self.manager("<html></html>").missions), ["9"])


if __name__ == "__main__":
    unittest.main()
