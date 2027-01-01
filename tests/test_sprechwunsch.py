import unittest
from unittest import mock

from missionchief import sprechwunsch
from missionchief.sprechwunsch import Sprechwunsch, status5_ids


class Status5Test(unittest.TestCase):
    def test_only_status5_vehicles(self):
        vehicles = [{"id": 1, "fms_real": 5}, {"id": 2, "fms_real": 4}, {"id": 3, "fms_real": 5}, {"id": 4}]
        self.assertEqual(status5_ids(vehicles), [1, 3])

    @mock.patch.object(sprechwunsch.activity, "log")
    def test_transports_in_one_page_script_and_counts_results(self, log):
        browser, api = mock.Mock(), mock.Mock()
        browser.execute_async_script.return_value = {"1": "patient", "3": "no target", "5": "prisoner"}
        vehicles = [{"id": i, "fms_real": 5} for i in (1, 3, 5)]

        result = Sprechwunsch(browser, api).sprechwunsch(vehicles)

        self.assertEqual(result, {"patient": 1, "no target": 1, "prisoner": 1})
        self.assertEqual(browser.execute_async_script.call_count, 1)
        self.assertEqual(browser.execute_async_script.call_args[0][1], [1, 3, 5])
        browser.get.assert_not_called()  # no page navigation
        self.assertEqual(log.call_count, 2)

    def test_refused_transport_is_tried_again_soon(self):
        bot = Sprechwunsch(mock.Mock(), mock.Mock())
        bot.browser.execute_async_script.return_value = {"1": "error 422", "2": "patient"}
        vehicles = [{"id": 1, "fms_real": 5}, {"id": 2, "fms_real": 5}]
        with mock.patch.object(sprechwunsch, "activity"), mock.patch.object(sprechwunsch, "problems") as problems, \
                mock.patch.object(sprechwunsch, "remember_transports"), \
                mock.patch.object(sprechwunsch.time, "time", side_effect=[1000, 1010, 1025]):
            self.assertEqual(bot.sprechwunsch(vehicles), {"error 422": 1, "patient": 1})
            self.assertEqual(bot.sprechwunsch(vehicles), {})
            bot.sprechwunsch(vehicles)
        self.assertEqual(bot.browser.execute_async_script.call_args[0][1], [1])
        self.assertIn("HTTP 422", problems.note.call_args[0][0])

    def test_limit_per_cycle(self):
        browser, api = mock.Mock(), mock.Mock()
        browser.execute_async_script.return_value = {}
        api.vehicles.return_value = [{"id": i, "fms_real": 5} for i in range(200)]
        Sprechwunsch(browser, api).sprechwunsch()
        self.assertEqual(len(browser.execute_async_script.call_args[0][1]), sprechwunsch.MAX_PER_CYCLE)

    def test_nothing_waiting_does_nothing(self):
        browser, api = mock.Mock(), mock.Mock()
        self.assertEqual(Sprechwunsch(browser, api).sprechwunsch([{"id": 1, "fms_real": 2}]), {})
        browser.execute_async_script.assert_not_called()

    def test_recently_handled_vehicles_are_skipped(self):
        browser, api = mock.Mock(), mock.Mock()
        browser.execute_async_script.return_value = {}
        bot = Sprechwunsch(browser, api)
        bot.sprechwunsch([{"id": 1, "fms_real": 5}])
        bot.sprechwunsch([{"id": 1, "fms_real": 5}, {"id": 2, "fms_real": 5}])
        self.assertEqual(browser.execute_async_script.call_args[0][1], [2])

    def test_handled_vehicle_is_retried_after_the_pause(self):
        browser, api = mock.Mock(), mock.Mock()
        browser.execute_async_script.return_value = {}
        bot = Sprechwunsch(browser, api)
        bot.recent = {1: 0}  # handled long ago
        bot.sprechwunsch([{"id": 1, "fms_real": 5}])
        self.assertEqual(browser.execute_async_script.call_args[0][1], [1])

    @mock.patch.object(sprechwunsch.activity, "log")
    def test_stranded_trailer_is_fetched_by_one_vehicle_only(self, log):
        browser, api = mock.Mock(), mock.Mock()
        browser.execute_async_script.return_value = {"1": "tow"}
        bot, trailer = Sprechwunsch(browser, api), [{"id": 1, "fms_real": 5}]
        with mock.patch.object(sprechwunsch.time, "time", return_value=10_000) as clock:
            self.assertEqual(bot.sprechwunsch(trailer), {"tow": 1})
            self.assertIn("Anhänger", log.call_args[0][1])
            clock.return_value += sprechwunsch.TOW_SECONDS - 1  # the towing vehicle is still on its way
            self.assertEqual(bot.sprechwunsch(trailer), {})
            clock.return_value += 2
            self.assertEqual(bot.sprechwunsch(trailer), {"tow": 1})


class PrisonerTest(unittest.TestCase):
    def mission(self, page, links):
        from missionchief import mission
        m = mission.Mission.__new__(mission.Mission)
        m.id, m.title = "7", "Cannabisplantage"
        m.browser = mock.Mock(page_source=page)
        m.browser.execute_script.return_value = links
        m.browser.execute_async_script.return_value = True
        m._open = mock.Mock()
        return m

    @mock.patch("missionchief.mission.activity.log")
    def test_sends_each_car_to_its_first_cell(self, log):
        m = self.mission("<div>Gefangene sollen abtransportiert werden.</div>",
                         ["/vehicles/1/gefangener/9?x=1", "/vehicles/2/gefangener/9?x=1"])
        self.assertEqual(m._transport_prisoners(), 2)
        hrefs = [c.args[1] for c in m.browser.execute_async_script.call_args_list]
        self.assertEqual(hrefs, ["/vehicles/1/gefangener/9?x=1", "/vehicles/2/gefangener/9?x=1"])
        m._open.assert_called_once()

    def test_one_car_for_each_prisoner_but_not_all_police(self):
        from missionchief import prisoners
        def cars(text, free):
            return prisoners.cars_needed(mock.Mock(**{"execute_script.return_value": text}), [52, 32], free)
        self.assertEqual(cars(" 9 Gefangene ", {32: 100, 52: 3}), 9)
        self.assertEqual(cars("32 Gefangene", {32: 189}), prisoners.MAX_CARS)
        self.assertEqual(cars("32 Gefangene", {32: 12}), 3)
        self.assertEqual(cars("32 Gefangene", {}), 1)
        self.assertEqual(cars("", {32: 100}), 1)

    def test_nothing_without_prisoners(self):
        m = self.mission("<div>Fehlende Fahrzeuge: 1 FuStW</div>", [])
        self.assertEqual(m._transport_prisoners(), 0)
        m.browser.execute_async_script.assert_not_called()


class RthTest(unittest.TestCase):
    def test_patient_alert_asks_for_rth(self):
        from missionchief.alerts import parse_patient_alert
        self.assertEqual(parse_patient_alert("Wir benötigen: RTH", {}), {"RTH": 1})
        self.assertEqual(parse_patient_alert("Wir benötigen: RTW, RTH", {"RTH": 1}), {"RTW": 1, "RTH": 2})

    def test_rth_winde_counts_as_rth(self):
        from missionchief import mission
        self.assertEqual(mission.vehicle_manager.getID("RTH"), [31, 157])

    def test_new_names(self):
        from missionchief import mission
        vm = mission.vehicle_manager
        self.assertEqual(vm.getID("Gerätekraftwagen\xa0(GKW)"), [39])
        self.assertEqual(vm.getID("THW-Einsatzleitung (MTW-TZ)"), [40])
        self.assertEqual(vm.getID("Lüfter"), [114, 115, 116])
        self.assertEqual(vm.getID("Schmutzwasserpumpe"), [101])


if __name__ == "__main__":
    unittest.main()
