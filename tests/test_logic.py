"""
Offline tests for the dispatch logic (no browser, no login).
Run from the project root:  python -m unittest discover -s tests
"""
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

import tempfile  # noqa: E402
from missionchief import activity  # noqa: E402
_tmp = tempfile.mkdtemp()
activity.LOG_FILE = os.path.join(_tmp, "activity.jsonl")  # keep test runs out of the real log
activity.STATE_FILE = os.path.join(_tmp, "state.json")
from missionchief import utils  # noqa: E402
from missionchief import mission as mission_module  # noqa: E402
from missionchief.alerts import addToDic  # noqa: E402


class FakeBox:
    def __init__(self, value, type_id):
        self.value, self.type_id, self.selected, self.enabled, self.km = value, type_id, False, True, None


class FakeBrowser:
    def __init__(self, boxes):
        self.boxes = boxes
        self.alarm_clicks = 0

    def find_elements(self, by, selector):
        return []

    def find_element(self, by, selector):
        if selector == "mission_alarm_btn":
            return "ALARM"
        raise utils.NoSuchElementException()

    def execute_script(self, script, argument=None):
        if script == utils.READ_BOXES_JS:
            return [[b.value, str(b.type_id), b.km, b.enabled and not b.selected] for b in self.boxes]
        if script == utils.TICK_JS:
            ticked = [b for vid in argument for b in self.boxes if b.value == vid and b.enabled]
            for b in ticked:
                b.selected = True
            return [b.value for b in ticked]
        if argument == "ALARM":
            self.alarm_clicks += 1


class LimitedListBrowser(FakeBrowser):
    """Mission page that shows only nearby vehicles; each 'Mehr Fahrzeuge laden' click adds a page."""

    class Link:
        def __init__(self, owner):
            self.owner = owner

        def is_displayed(self):
            return bool(self.owner.pages)

    def __init__(self, near, *pages):
        super().__init__(near)
        self.pages, self.loaded, self.link = list(pages), False, self.Link(self)

    def find_elements(self, by, selector):
        if selector == utils.LOAD_MORE_SELECTOR:
            return [self.link]
        if selector == "input.vehicle_checkbox":
            return self.boxes
        return super().find_elements(by, selector)

    def execute_script(self, script, argument=None):
        if argument is self.link:
            self.loaded, self.boxes = True, self.boxes + self.pages.pop(0)
        return super().execute_script(script, argument)


@mock.patch.object(utils.time, "sleep", lambda *_: None)
@mock.patch.dict(utils._claims, clear=True)
class LoadMoreVehiclesTest(unittest.TestCase):
    def test_loads_far_vehicles_when_needed_type_is_not_listed(self):
        browser = LimitedListBrowser([FakeBox("1", 30)], [FakeBox("2", 29)])
        self.assertEqual(utils.dispatch(browser, {"NEF": ([29], 1)}), {"NEF": 1})
        self.assertTrue(browser.loaded)

    def test_does_not_load_when_enough_are_listed(self):
        browser = LimitedListBrowser([FakeBox("3", 30)], [FakeBox("4", 30)])
        self.assertEqual(utils.dispatch(browser, {"LF": ([30], 1)}), {"LF": 1})
        self.assertFalse(browser.loaded)

    def test_loads_every_page_until_the_type_is_found(self):
        browser = LimitedListBrowser([FakeBox("1", 30)], [FakeBox("2", 30)], [FakeBox("3", 33)], [FakeBox("4", 33)])
        self.assertEqual(utils.dispatch(browser, {"GW-Höhenrettung": ([33], 1)}), {"GW-Höhenrettung": 1})
        self.assertEqual(len(browser.pages), 1, "the last page was not needed")

    def test_disabled_and_claimed_vehicles_do_not_count_as_listed(self):
        # seen live: the only NEA50 nearby had no towing vehicle, the mission waited 50 minutes
        disabled, taken = FakeBox("1", 110), FakeBox("2", 110)
        disabled.enabled = False
        utils.claim_vehicle("2")
        browser = LimitedListBrowser([disabled, taken], [FakeBox("3", 110)])
        self.assertEqual(utils.dispatch(browser, {"NEA50": ([110], 1)}), {"NEA50": 1})
        self.assertFalse(disabled.selected or taken.selected)


class ParseVehicleListTest(unittest.TestCase):
    def test_parses_missing_text(self):
        text = "Fehlende Fahrzeuge: 2 Löschfahrzeuge, 1 ELW 1, 1 Funkstreifenwagen"
        self.assertEqual(utils.parse_vehicle_list(text),
                         {"Löschfahrzeuge": 2, "ELW 1": 1, "Funkstreifenwagen": 1})

    def test_ignores_items_without_amount_and_empty_text(self):
        self.assertEqual(utils.parse_vehicle_list("Wir benötigen: Wasser"), {})
        self.assertEqual(utils.parse_vehicle_list(""), {})

    def test_sums_over_lines(self):
        self.assertEqual(utils.parse_vehicle_list("A: 1 RTW\nB: 2 RTW"), {"RTW": 3})


class AlertsCountTest(unittest.TestCase):
    def test_counts_each_patient(self):
        d = {}
        for _ in range(3):
            addToDic(d, "RTW")
        addToDic(d, "KdoW-LNA", stack=False)
        addToDic(d, "KdoW-LNA", stack=False)
        self.assertEqual(d, {"RTW": 3, "KdoW-LNA": 1})

    def test_only_red_alerts_count(self):
        class El:
            def __init__(self, text):
                self.text = text

        class B:
            def find_elements(self, by, xpath):
                assert "alert-danger" in xpath  # patients without alert are never read
                return [El("Wir benötigen: NEF"), El("Wir benötigen: RTW, NEF")]

        from missionchief.alerts import alerts
        self.assertEqual(alerts(B()), {"NEF": 2, "RTW": 1})


@mock.patch.object(utils.time, "sleep", lambda *_: None)
@mock.patch.dict(utils._claims, clear=True)
class DispatchTest(unittest.TestCase):
    def test_single_alarm_click_for_all_types(self):
        browser = FakeBrowser([FakeBox("1", 30), FakeBox("2", 30), FakeBox("3", 3)])
        sent = utils.dispatch(browser, {"LF": ([30], 2), "ELW 1": ([3], 1)})
        self.assertEqual(sent, {"LF": 2, "ELW 1": 1})
        self.assertEqual(browser.alarm_clicks, 1)

    def test_overlapping_types_do_not_reuse_vehicle(self):
        # HLF (type 30) counts as Löschfahrzeug and as Rüstwagen; only one exists
        browser = FakeBrowser([FakeBox("7", 30)])
        sent = utils.dispatch(browser, {"Löschfahrzeug": ([30], 1), "Rüstwagen": ([30, 4], 1)})
        self.assertEqual(sum(sent.values()), 1)

    def test_a_vehicle_locked_by_another_tick_is_replaced(self):
        trailer, tow, other = FakeBox("1", 110), FakeBox("2", 30), FakeBox("3", 30)

        class Page(FakeBrowser):
            def execute_script(self, script, argument=None):
                if script == utils.TICK_JS and "1" in argument:
                    tow.enabled = False  # it pulls the trailer
                return super().execute_script(script, argument)

        browser = Page([trailer, tow, other])
        self.assertEqual(utils.dispatch(browser, {"NEA50": ([110], 1), "LF": ([30], 1)}), {"NEA50": 1, "LF": 1})
        self.assertTrue(other.selected)
        self.assertFalse(utils.is_claimed("2"))
        self.assertEqual(browser.alarm_clicks, 1)

    def test_no_alarm_when_nothing_needed_or_available(self):
        browser = FakeBrowser([])
        self.assertEqual(utils.dispatch(browser, {"LF": ([30], 0)}), {"LF": 0})
        self.assertEqual(utils.dispatch(browser, {"LF": ([30], 1)}), {"LF": 0})
        self.assertEqual(browser.alarm_clicks, 0)


class PatientAliasTest(unittest.TestCase):
    def test_lna_and_orgl_short_forms(self):
        from missionchief.alerts import parse_patient_alert
        counts = {}
        for _ in range(7):
            parse_patient_alert("Wir benötigen: LNA", counts)
        parse_patient_alert("Wir benötigen: OrgL, NEF", counts)
        self.assertEqual(counts, {"KdoW-LNA": 1, "KdoW-OrgL": 1, "NEF": 1})

    def test_carrying_help_and_mountain_rescue(self):
        from missionchief.alerts import parse_patient_alert
        counts = {}
        for _ in range(2):
            parse_patient_alert("Wir benötigen: Tragehilfe (z.B. durch ein LF)", counts)
        parse_patient_alert("Wir benötigen: Bergrettung, RTW", counts)
        self.assertEqual(counts, {"Löschfahrzeug (LF)": 1, "Bergrettungsfahrzeug": 1, "RTW": 1})
        for name in counts:
            self.assertTrue(mission_module.vehicle_manager.getID(name))
        self.assertEqual(mission_module.vehicle_manager.getID("Polizeipferde"), [134, 135])

    def test_names_the_game_uses_for_drones_water_cannons_and_stairs(self):
        ids = mission_module.vehicle_manager.getID
        self.assertEqual(ids("Drohneneinheit")[0], 126)
        self.assertEqual(ids("Drohneneinheiten"), ids("Drohneneinheit"))
        self.assertEqual((ids("Wasserwerfer"), ids("Rettungstreppen")), ([72], [76]))

    def test_prisoner_label_maps_to_gefkw_then_fustw(self):
        self.assertEqual(mission_module.vehicle_manager.getID(mission_module.PRISONER_LABEL), [52, 32])


class MissionSelectionTest(unittest.TestCase):
    def m(self, state, next_check=0, missing="", patients=""):
        x = mission_module.Mission(browser=None, href=f"https://x/missions/{state}{next_check}")
        x.list_state, x.next_check, x.list_missing, x.list_patients = state, next_check, missing, patients
        return x

    def test_skips_yellow_and_idle_green(self):
        from missionchief import mission_manager as mm
        self.assertFalse(mm.needs_attention(self.m("yellow")))
        self.assertFalse(mm.needs_attention(self.m("green")))
        self.assertTrue(mm.needs_attention(self.m("green", missing="Fehlende Fahrzeuge: 1 ELW 1")))
        self.assertTrue(mm.needs_attention(self.m("green", patients="Max\nWir benötigen: NEF")))
        self.assertTrue(mm.needs_attention(self.m("red")))

    def test_red_first_then_oldest_and_not_before_due(self):
        from missionchief import mission_manager as mm
        red_late, unknown_early, red_early = self.m("red", 5), self.m("unknown", 1), self.m("red", 2)
        not_due = self.m("red", 999)
        due, skipped = mm.select_due([red_late, unknown_early, red_early, not_due], now=100, batch=2)
        self.assertEqual(due, [red_early, red_late])
        self.assertEqual(skipped, [])

    def test_better_paid_first_within_colour(self):
        from missionchief import mission_manager as mm
        cheap, rich = self.m("red", 1), self.m("red", 2)
        cheap.type_id, rich.type_id = "1", "2"
        due, _ = mm.select_due([cheap, rich], now=100, batch=5, credits={"1": 200, "2": 5000})
        self.assertEqual(due, [rich, cheap])

    def test_hopeless_when_needed_type_not_free_anywhere(self):
        from missionchief import mission_manager as mm
        elw2 = self.m("red", missing="Fehlende Fahrzeuge: 1 ELW 2")
        self.assertTrue(mm.is_hopeless(elw2, free={30: 50}))
        self.assertFalse(mm.is_hopeless(elw2, free={34: 1}))
        self.assertFalse(mm.is_hopeless(elw2, free=None), "without vehicle data never skip")
        due, skipped = mm.select_due([elw2], now=100, batch=5, free={30: 50})
        self.assertEqual((due, skipped), ([], [elw2]))

    def test_not_hopeless_if_any_need_can_be_served_or_unknown(self):
        from missionchief import mission_manager as mm
        mixed = self.m("red", missing="Fehlende Fahrzeuge: 1 ELW 2, 1 ELW 1")
        self.assertFalse(mm.is_hopeless(mixed, free={3: 1}))
        fresh = self.m("red")  # nothing known yet -> must be opened
        self.assertFalse(mm.is_hopeless(fresh, free={}))
        patient = self.m("red", missing="Fehlende Fahrzeuge: 1 ELW 2", patients="Wir benötigen: NEF")
        self.assertFalse(mm.is_hopeless(patient, free={}))

    def test_unmet_rest_of_last_check_counts(self):
        from missionchief import mission_manager as mm
        x = self.m("red")
        x.last_status, x.unmet = "error", {"NEF": ([29], 1)}
        self.assertTrue(mm.is_hopeless(x, free={30: 3}))
        self.assertFalse(mm.is_hopeless(x, free={29: 1}))


class MergeByTypeTest(unittest.TestCase):
    def test_spelling_variants_use_max_not_sum(self):
        wanted = mission_module.merge_by_type(
            {"Löschfahrzeug (LF)": 1, "Löschfahrzeuge (LF)": 4, "Löschfahrzeuge": 6, "ELW 1": 2})
        amounts = sorted(a for _, a in wanted.values())
        self.assertEqual(amounts, [2, 6])

    def test_personnel_and_water_become_lf(self):
        needs = mission_module.translate_special({"Feuerwehrleute": 22, "l. Wasser": 6000, "ELW 1": 1})
        self.assertEqual(needs, {"Löschfahrzeug (LF)": 3, "ELW 1": 1})

    def test_new_mappings(self):
        vm = mission_module.vehicle_manager
        self.assertEqual(vm.getID("Bergrettungsfahrzeuge"), [150, 149])
        self.assertEqual(vm.getID("Hubschrauber mit Winde"), [157, 156])
        self.assertEqual(vm.getID("Radlader (BRmG R)"), [43])
        self.assertEqual(vm.getID("Bahnrettungsfahrzeug"), [162, 163, 164])

    def test_rescue_at_sea(self):
        ids = mission_module.vehicle_manager.getID
        self.assertEqual(ids("Seenotrettungsboote oder Seenotrettungskreuzer"), [160, 159])
        self.assertEqual(ids("Seenotrettungskreuzer"), [159])

    def test_boats_wheel_loader_rest_and_pumps(self):
        self.assertEqual(mission_module.merge_by_type({"Boote": 2}), {"Boote": ([70, 66, 71], 2)})
        self.assertEqual(mission_module.merge_by_type({"Boot": 1})["Boot"][1], 1)
        both = mission_module.merge_by_type({"R": 2, "Radlader (BRmG R)": 2})
        self.assertEqual(list(both.values()), [([43], 2)])  # one need, not two
        pumps = mission_module.merge_by_type({"Löschfahrzeuge": 3, "Feuerlöschpumpen (z. B. LF)": 1})
        self.assertEqual([amount for _, amount in pumps.values()], [3])

    def test_substitutes_for_notarzt_and_rtw(self):
        vm = mission_module.vehicle_manager
        self.assertEqual(vm.getID("NEF")[0], 29)
        self.assertIn(74, vm.getID("NEF"))  # NAW
        self.assertIn(31, vm.getID("NEF"))  # RTH
        self.assertEqual(vm.getID("RTW"), [28, 74])

    def test_ignores_numeric_artefacts(self):
        self.assertEqual(mission_module.merge_by_type({"150": 1}), {})

    def test_caption_with_several_type_ids(self):
        ids = mission_module.vehicle_manager.getID("NEA50")
        self.assertEqual(sorted(ids), [110, 111])


class LearnedRequirementsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base, self.own = os.path.join(folder.name, "base.json"), os.path.join(folder.name, "own.json")
        self.shipped = '{"BRAND": {"ELW 1": {"amount": 2, "ids": [3]}, "LF": 4}}'  # one amount in the old format
        with open(self.base, "w", encoding="utf-8") as file:
            file.write(self.shipped)
        patcher = mock.patch.multiple(mission_module, HISTORY_FILE=self.own, BASE_HISTORY_FILE=self.base)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_starts_with_the_shipped_knowledge_and_never_writes_it(self):  # a changed file there would block updates
        self.assertEqual(mission_module.known_needs("BRAND"), ({"ELW 1": 2, "LF": 4}, True))
        mission_module.learn_requirements("BRAND", {"ELW 1": 3, "LF": 1, "RTW": 5})
        self.assertEqual(mission_module.known_needs("BRAND")[0], {"ELW 1": 3, "LF": 4})
        with open(self.base, encoding="utf-8") as file:
            self.assertEqual(file.read(), self.shipped)

    def test_wrong_shipped_amounts_are_read_again_once(self):
        with open(self.own, "w", encoding="utf-8") as file:
            json.dump({"KLEINE ÖLSPUR": {"checked": 1798028101, "needs": {"Löschfahrzeuge (LF)": 5}}}, file)
        self.assertEqual(mission_module.known_needs("KLEINE ÖLSPUR"), ({}, False))
        mission_module.replace_requirements("KLEINE ÖLSPUR", {"Löschfahrzeuge": 1})
        self.assertEqual(mission_module.known_needs("KLEINE ÖLSPUR"), ({"Löschfahrzeuge": 1}, True))

    def test_unknown_title_needs_the_help_page(self):
        self.assertEqual(mission_module.known_needs("NEU"), ({}, False))
        mission_module.learn_requirements("NEU", {"LF": 1})  # the game named one vehicle, the rest is still unknown
        self.assertEqual(mission_module.known_needs("NEU"), ({"LF": 1}, False))

    def test_old_entries_are_read_again_and_may_shrink(self):
        mission_module.save_history({"BRAND": {"checked": 5, "needs": {"LF": 9, "ELW 1": 2}}})
        m = mission_module.Mission(browser=mock.Mock(), href="https://x/missions/1")
        m.title, m.medical, m._open = "BRAND", False, mock.Mock()
        with mock.patch.object(mission_module, "findInfo", side_effect=OSError):
            self.assertEqual(m._known_requirements(), {"LF": 9, "ELW 1": 2})  # not readable: keep what is known
        with mock.patch.object(mission_module, "findInfo", return_value={"LF": 3}) as help_page:
            self.assertEqual(m._known_requirements(), {"LF": 3})
            self.assertEqual(m._known_requirements(), {"LF": 3})
            help_page.assert_called_once()


class MissionDecisionTest(unittest.TestCase):
    def make_mission(self, title, driving=False, at_scene=False, missing=None, patients=None):
        m = mission_module.Mission(browser=mock.Mock(), href="https://x/missions/123")
        present = {"mission_vehicle_driving": driving, "mission_vehicle_at_mission": at_scene,
                   "h2_vehicles_at_mission": False}
        m._open = mock.Mock()
        m.browser.execute_script.return_value = []  # no vehicles in the tables
        m._collect_event_item = mock.Mock(return_value=False)
        m._transport_prisoners = mock.Mock(return_value=0)
        m._read_capacity = mock.Mock(return_value={})
        m._patient_count = mock.Mock(return_value=0)
        m._read_title = mock.Mock(return_value=title)
        m._exists = mock.Mock(side_effect=lambda eid: present[eid])
        m._read_missing = mock.Mock(return_value=(missing or {}, bool(missing)))
        m._known_requirements = mock.Mock(return_value={"ELW 1": 1})
        self.patients = patients or {}
        return m

    def run_process(self, m, sent=None):
        with mock.patch.object(mission_module, "dispatch",
                               return_value=sent or {}) as disp, \
                mock.patch.object(mission_module, "alerts", return_value=self.patients), \
                mock.patch.object(mission_module, "learn_requirements"):
            status = m.process()
        return status, disp

    def test_only_water_missing_is_still_dispatched(self):
        m = self.make_mission("GROSSER FELDBRAND", at_scene=True)
        water = {"Wasser (l)": ([30], 6000, lambda t, v: 2000)}
        m._read_capacity = mock.Mock(return_value=water)
        status, disp = self.run_process(m, sent={"Wasser (l)": 6000})
        self.assertEqual(status, "sent")
        self.assertEqual(disp.call_args[0][1], water)

    def test_number_of_prisoners_is_not_learned_and_cars_on_the_way_count(self):
        label = mission_module.PRISONER_LABEL
        m = self.make_mission("ANSCHLAG", at_scene=True, missing={label: 9})
        with mock.patch.object(mission_module, "dispatch", return_value={label: 9}) as disp, \
                mock.patch.object(mission_module, "alerts", return_value={}), \
                mock.patch.object(mission_module, "learn_requirements") as learn:
            m.process()
        self.assertEqual(disp.call_args[0][1], {label: ([52, 32], 9)})
        learn.assert_called_once_with("ANSCHLAG", {label: 1})
        m = self.make_mission("ANSCHLAG", driving=True, at_scene=True, missing={label: 9})
        with mock.patch.object(mission_module, "types_on_page", return_value={32: 9}):
            status, disp = self.run_process(m)
        self.assertEqual(status, "waiting")  # looked at again after 30 s, not 90
        disp.assert_not_called()

    def test_waits_while_vehicles_are_driving(self):
        m = self.make_mission("BRAND", driving=True)
        status, disp = self.run_process(m)
        self.assertEqual(status, "waiting")
        disp.assert_not_called()

    def test_mass_casualty_gets_doctor_and_leaders_with_the_first_alarm(self):
        m = self.make_mission("MASSENANFALL")
        m.certain_patients, m.expected_doctors = 35, 7
        _, disp = self.run_process(m)
        wanted = {k: v[1] for k, v in disp.call_args[0][1].items()}
        self.assertEqual(wanted, {"ELW 1": 1, "RTW": 30, "NEF": 7, "KdoW-LNA": 1, "KdoW-OrgL": 1})
        m = self.make_mission("UNFALL")
        m.certain_patients = 5
        self.assertEqual(m._first_medical_needs(), {"RTW": 5, "KdoW-LNA": 1})
        m.certain_patients = 4
        self.assertEqual(m._first_medical_needs(), {"RTW": 4})

    def test_leaders_leave_with_the_first_alarm_when_many_patients_are_possible(self):
        m = self.make_mission("VERKEHRSUNFALL MIT LINIENBUS")
        m.likely_patients = 20
        self.run_process(m)
        self.assertEqual(set(m.unmet), {"ELW 1"})  # never a shortage
        m = self.make_mission("BRENNENDER BUS")
        m.likely_patients = 11
        _, disp = self.run_process(m, sent={"ELW 1": 1, "KdoW-LNA": 1, "KdoW-OrgL": 1})
        self.assertEqual({k: v[1] for k, v in disp.call_args[0][1].items()}, {"ELW 1": 1, "KdoW-LNA": 1, "KdoW-OrgL": 1})
        self.assertEqual(self.run_process(m)[0], "done")
        self.assertEqual(set(m._likely_leaders({"KdoW-LNA": 1})), {"KdoW-OrgL"})

    def test_the_rest_is_sent_while_others_drive(self):
        m = self.make_mission("BRENNENDE WALDHÜTTE", driving=True, at_scene=True, missing={"RTW": 3},
                              patients={"RTW": 3, "KdoW-LNA": 1, "KdoW-OrgL": 1})
        m.browser.execute_script.return_value = [56, 28]  # OrgL and one RTW are on their way
        status, disp = self.run_process(m)
        self.assertEqual(status, "waiting")  # one more look first: a vehicle may just be leaving or arriving
        disp.assert_not_called()
        status, disp = self.run_process(m, sent={"KdoW-LNA": 1})
        self.assertEqual((status, {k: v[1] for k, v in disp.call_args[0][1].items()}), ("sent", {"KdoW-LNA": 1, "RTW": 2}))
        self.assertEqual(m.unmet, {})  # no shortage while it is being worked on
        m.browser.execute_script.return_value = [55, 56, 28, 28, 28]
        status, disp = self.run_process(m)
        self.assertEqual(status, "done")
        disp.assert_not_called()

    def test_patients_already_on_the_page_count_for_the_first_alarm(self):
        m = self.make_mission("ANSCHLAG AM VOLKSFEST")  # the game publishes no data for it
        m._patient_count.return_value = 74
        _, disp = self.run_process(m)
        self.assertEqual({k: v[1] for k, v in disp.call_args[0][1].items()},
                         {"ELW 1": 1, "RTW": 30, "NEF": 10, "KdoW-LNA": 1, "KdoW-OrgL": 1})

    def test_one_mission_never_gets_all_vehicles_of_a_kind(self):
        from missionchief import recall
        with mock.patch.object(recall, "_owned", {28: 100}):
            self.assertEqual(recall.most_for_one([28], 60, {28: 50}), 30)
            self.assertEqual(recall.most_for_one([28], 9, {28: 5}), 9)
            self.assertEqual(recall.most_for_one([28], 60, {28: 10}), 5)
            m = self.make_mission("MASSENANFALL", driving=True, at_scene=True, patients={"RTW": 60})
            m.browser.execute_script.return_value = [28] * 20  # those on their way are taken off first
            m.helicopters.free = {28: 50}
            self.run_process(m)
            self.assertEqual(self.run_process(m)[1].call_args[0][1]["RTW"][1], 30)

    def test_new_needs_are_looked_at_within_seconds(self):
        now = time.time()
        m = self.make_mission("BRAND", driving=True, at_scene=True, missing={"RTW": 3})
        self.run_process(m)
        self.assertLess(m.next_check - now, 5)  # the second look follows at once
        m.checked_at, m.next_check = now, now + 90
        m.list_news("", "3 Patienten")
        self.assertEqual(m.next_check, now + 90)  # nobody asks for anything
        m.list_news("", "3x Wir benötigen: RTW")
        self.assertEqual(m.next_check, now + mission_module.NEWS_AFTER)
        m.next_check = now + 90
        m.list_news("", "3x Wir benötigen: RTW")
        self.assertEqual(m.next_check, now + 90)

    def test_patients_ask_while_everybody_is_driving(self):
        m = self.make_mission("MASSENANFALL", driving=True, patients={"RTW": 4})
        self.run_process(m)
        status, disp = self.run_process(m, sent={"RTW": 4})
        self.assertEqual((status, disp.call_args[0][1]["RTW"][1]), ("sent", 4))

    def test_yellow_missions_are_no_shortage(self):
        from missionchief import mission_manager as mm
        m = self.make_mission("BRAND")
        m.list_state, m.list_missing = "yellow", "Fehlende Fahrzeuge: 1 RTW"
        self.assertTrue(mm.needs_attention(m))
        manager = mm.MissionManager(mock.Mock())
        manager.missions, manager.shortages = {"1": m}, mock.Mock()
        with mock.patch.object(manager, "_free_vehicles", return_value={}), mock.patch.object(mm.activity, "set_state"), \
                mock.patch.object(manager, "_sample_shortages"):
            manager.process_missions(5)
        manager.shortages.report.assert_called_once_with(m.id, {})

    def test_mass_casualty_gets_extra_helicopters(self):
        from missionchief.alliance_missions import free_helicopters
        label = mission_module.RTH_LABEL
        m = self.make_mission("MASSENANFALL")
        m.certain_patients, m.helicopters = 12, free_helicopters({157: 10})
        _, disp = self.run_process(m, sent={"RTW": 10, label: 2})
        self.assertEqual(disp.call_args[0][1][label], ([157], 2))
        self.assertNotIn(label, m.unmet)  # an extra, never a shortage to buy for
        self.assertEqual(m._extra_helicopters({"NEF": 1}), {})  # not again
        self.assertEqual(m.helicopters[157], 5)  # 3 of 10 stay free, 2 are gone

        m = self.make_mission("MASSENANFALL")
        m.certain_patients, m.helicopters = 40, free_helicopters({157: 4})
        self.assertEqual(m._extra_helicopters({"RTW": 1}), {label: ([157], 1)})
        m.helicopters = free_helicopters({31: 5, 157: 5})
        self.assertEqual(m._extra_helicopters({"RTW": 1, "RTH": 1})[label][1], 2)  # one is asked for anyway
        self.assertEqual(m._extra_helicopters({"Drehleiter": 1}), {})  # the patients are cared for
        for free in ({157: 3}, None):
            m.helicopters = free_helicopters(free)
            self.assertEqual(m._extra_helicopters({"RTW": 1}), {})
        m.certain_patients, m.helicopters = 4, free_helicopters({157: 10})
        self.assertEqual(m._extra_helicopters({"RTW": 1}), {})

    def test_partial_alarm_is_completed_while_the_others_drive(self):
        m = self.make_mission("MASSENANFALL")
        m.certain_patients = 4
        self.run_process(m, sent={"ELW 1": 1, "RTW": 1})
        self.assertEqual({k: v[1] for k, v in m.owed.items()}, {"RTW": 3})
        m._exists = mock.Mock(side_effect=lambda i: i == "mission_vehicle_driving")
        status, disp = self.run_process(m, sent={"RTW": 2})
        self.assertEqual((status, disp.call_args[0][1]["RTW"][1], list(disp.call_args[0][1])), ("sent", 3, ["RTW"]))
        self.run_process(m, sent={"RTW": 1})
        status, disp = self.run_process(m)  # complete: nothing is sent twice
        self.assertEqual((status, m.owed), ("waiting", {}))
        disp.assert_not_called()

    def test_yellow_mission_is_opened_only_when_an_owed_vehicle_is_free(self):
        from missionchief import mission_manager as mm
        m = self.make_mission("MASSENANFALL")
        m.list_state, m.owed = "yellow", {"RTW": ([28], 3)}
        self.assertEqual(mm.select_due([m], 10, 5, free={28: 2})[0], [m])
        self.assertEqual(mm.select_due([m], 10, 5, free={28: 0})[0], [])
        m.owed = {}
        self.assertEqual(mm.select_due([m], 10, 5, free={28: 2})[0], [])

    def test_patients_left_behind_get_another_ambulance(self):
        m = self.make_mission("HAUTREAKTION")
        m.alarmed = True  # first ambulance already left with a patient
        m._patient_count.return_value = 1
        status, disp = self.run_process(m, sent={"RTW": 1})
        self.assertEqual((status, disp.call_args[0][1]["RTW"][1]), ("sent", 1))
        m._patient_count.return_value = 0
        self.assertEqual(self.run_process(m)[0], "done")

    def test_mountain_patient_left_behind_gets_no_ambulance(self):
        m = self.make_mission("BLOCKIERTE BERGSTEIGER", patients={"Bergrettungsfahrzeug": 1})
        m.alarmed, m.list_state = True, "red"
        m._patient_count.return_value = 1
        _, disp = self.run_process(m, sent={"Bergrettungsfahrzeug": 1})
        self.assertEqual(list(disp.call_args[0][1]), ["Bergrettungsfahrzeug"])

    def test_lost_alarm_is_repeated_only_while_red(self):
        m = self.make_mission("STROMAUSFALL")
        m.alarmed, m.list_state = True, "green"
        self.assertEqual(self.run_process(m)[0], "done")
        m.list_state = "red"
        status, disp = self.run_process(m, sent={"ELW 1": 1})
        self.assertEqual((status, list(disp.call_args[0][1])), ("sent", ["ELW 1"]))

    def test_medical_mission_gets_one_ambulance_per_patient(self):
        m = self.make_mission("HAUTREAKTION")
        m.medical = True
        m._known_requirements.return_value = {"RTW": 1}
        m._patient_count.return_value = 2
        _, disp = self.run_process(m, sent={"RTW": 2})
        self.assertEqual(disp.call_args[0][1]["RTW"][1], 2)

    def test_certain_patients_get_ambulances_with_the_first_alarm(self):
        m = self.make_mission("VERKEHRSUNFALL")
        m.certain_patients = 2
        _, disp = self.run_process(m, sent={"ELW 1": 1, "RTW": 2})
        self.assertEqual({k: v[1] for k, v in disp.call_args[0][1].items()}, {"ELW 1": 1, "RTW": 2})
        self.assertEqual(self.run_process(m)[0], "done")  # not again; from now on the patients ask

        m = self.make_mission("FLUGZEUG ABGESTÜRZT")
        m.certain_patients = 120
        _, disp = self.run_process(m, sent={"ELW 1": 1})
        self.assertEqual(disp.call_args[0][1]["RTW"][1], mission_module.MAX_FIRST_RTW)

        m = self.make_mission("ABGESTÜRZTER WANDERER")
        m.certain_patients = 1
        m._known_requirements.return_value = {"GW-Bergrettung": 1}
        _, disp = self.run_process(m, sent={"GW-Bergrettung": 1})
        self.assertNotIn("RTW", disp.call_args[0][1])

    def test_krankentransport_not_sent_twice(self):
        m = self.make_mission("KRANKENTRANSPORT")
        status, disp = self.run_process(m, sent={"KTW": 1})
        self.assertEqual(status, "sent")
        status, disp = self.run_process(m)
        self.assertEqual(status, "done")
        disp.assert_not_called()

    def test_transfer_whose_vehicle_never_left_is_alarmed_again(self):
        m = self.make_mission("INTENSIVVERLEGUNG (NEUROLOGIE)")
        m.alarmed, m.list_state = True, "red"
        status, disp = self.run_process(m, sent={"ITW": 1})
        self.assertEqual((status, disp.call_args[0][1]), ("sent", {"ITW": ([97, 193], 1)}))
        m.list_state = "yellow"
        self.assertEqual(self.run_process(m)[0], "done")

    def test_first_alarm_uses_known_requirements(self):
        m = self.make_mission("BRAND")
        status, disp = self.run_process(m, sent={"ELW 1": 1})
        self.assertEqual(status, "sent")
        self.assertIn("ELW 1", disp.call_args[0][1])

    def test_vehicles_the_fleet_cannot_provide_are_not_sent_but_counted(self):
        from missionchief import recall
        self.addCleanup(setattr, recall, "_owned", None)
        recall.set_fleet([{"vehicle_type": 3}])
        m = self.make_mission("BRAND", at_scene=True, missing={"ELW 1": 2})
        status, disp = self.run_process(m)
        self.assertEqual((status, disp.call_args[0][1], m.unmet["ELW 1"][1]), ("error", {}, 2))

    def test_realarm_from_missing_vehicles(self):
        m = self.make_mission("BRAND", at_scene=True, missing={"ELW 1": 1})
        m.alarmed = True
        status, disp = self.run_process(m, sent={"ELW 1": 1})
        self.assertEqual(status, "sent")
        m._known_requirements.assert_not_called()

    def test_done_when_on_scene_and_nothing_missing(self):
        m = self.make_mission("BRAND", at_scene=True)
        m.alarmed = True
        status, disp = self.run_process(m)
        self.assertEqual(status, "done")
        disp.assert_not_called()

    def test_patients_get_rtw_even_without_missing_vehicles(self):
        m = self.make_mission("BRAND", at_scene=True, patients={"RTW": 2})
        m.alarmed = True
        status, disp = self.run_process(m, sent={"RTW": 2})
        self.assertEqual(disp.call_args[0][1]["RTW"][1], 2)


class KnownRequirementsTest(unittest.TestCase):
    def known(self, entry):
        m = mission_module.Mission(browser=mock.Mock(), href="https://x/missions/1")
        m.title = "SCHÄDELVERLETZUNG"
        with mock.patch.object(mission_module, "load_history", return_value={m.title: {"checked": time.time(), "needs": entry}}):
            return m._known_requirements()

    def test_medical_mission_gets_its_first_ambulance(self):
        self.assertEqual(self.known({"NEF": 1, "RTW": 1}), {"RTW": 1})

    def test_medical_mission_ignores_history_of_a_namesake(self):
        # "Hautreaktion ..." exists as ambulance mission and as mountain rescue mission
        m = mission_module.Mission(browser=mock.Mock(), href="https://x/missions/1")
        m.title, m.medical = "HAUTREAKTION", True
        with mock.patch.object(mission_module, "load_history", return_value={m.title: {"checked": time.time(), "needs": {"ATV": 1}}}):
            self.assertEqual(m._known_requirements(), {"RTW": 1})

    def test_patient_vehicles_are_left_out_next_to_others(self):
        self.assertEqual(self.known({"RTW": 2, "ELW 1": 1}), {"ELW 1": 1})


class FailedMissionTest(unittest.TestCase):
    def failed(self, free_then):
        x = mission_module.Mission(browser=None, href="https://x/missions/9")
        x.list_state, x.last_status = "red", "error"
        x.unmet = {"NEF": ([29], 1)}
        x.free_at_failure, x.failed_at = {(29,): free_then}, 1000
        return x

    def test_skipped_until_an_additional_vehicle_becomes_free(self):
        from missionchief import mission_manager as mm
        x = self.failed(free_then=4)  # 4 NEF free in the game, none offered on the page
        self.assertTrue(mm.is_hopeless(x, {29: 4}, now=1100))
        self.assertTrue(mm.is_hopeless(x, {29: 2}, now=1100))
        self.assertFalse(mm.is_hopeless(x, {29: 5}, now=1100))

    def test_forced_recheck_after_timeout(self):
        from missionchief import mission_manager as mm
        x = self.failed(free_then=4)
        self.assertFalse(mm.is_hopeless(x, {29: 4}, now=1000 + mm.FORCED_RECHECK))


class ParallelTest(unittest.TestCase):
    def test_vehicle_claimed_by_one_browser_is_skipped_by_others(self):
        self.assertTrue(utils.claim_vehicle("v1", now=1000))
        self.assertFalse(utils.claim_vehicle("v1", now=1030))
        self.assertTrue(utils.claim_vehicle("v1", now=1000 + utils.CLAIM_SECONDS))
        utils.release_vehicles(["v1"])
        self.assertTrue(utils.claim_vehicle("v1", now=2000))

    def test_pool_gives_each_mission_to_exactly_one_browser(self):
        from missionchief import workers
        from missionchief.workers import WorkerPool, split
        self.assertEqual(split([1, 2, 3, 4, 5], 2), [[1, 3, 5], [2, 4]])
        seen = []

        class FakeMission:
            def __init__(self, n):
                self.n, self.browser = n, None

            def process(self):
                seen.append((self.n, self.browser))
                return "sent"

        main, extras = mock.Mock(), [mock.Mock(), mock.Mock()]
        with mock.patch.object(workers, "share_session"):
            pool = WorkerPool(main, mock.Mock(side_effect=extras), 3)
            self.addCleanup(pool.close)
            self.assertEqual((len(pool), pool.browsers), (3, [main]))
            pool.process([FakeMission(i) for i in range(3)])
            self.assertEqual(pool.browsers, [main])  # little to do: no further browser
            seen.clear()
            result = pool.process([FakeMission(i) for i in range(7)])
        self.assertEqual(sorted(n for n, _ in seen), list(range(7)))
        self.assertEqual({id(b) for _, b in seen}, {id(b) for b in (main, *extras)})
        self.assertEqual(len(result), 7)
        extras[0].get.assert_called_with(workers.EMPTY_PAGE)  # an open game page keeps the processor busy
        main.get.assert_not_called()
        with mock.patch.object(workers.time, "time", return_value=workers.time.time() + workers.CLOSE_AFTER + 1):
            pool.process([])
        self.assertEqual(pool.browsers, [main])
        for extra in extras:
            extra.quit.assert_called_once()

    def test_pool_goes_on_without_a_browser_that_does_not_start(self):
        from missionchief import workers
        main = mock.Mock()
        pool = workers.WorkerPool(main, mock.Mock(side_effect=OSError("weg")), 2)
        self.addCleanup(pool.close)
        missions = [mock.Mock(**{"process.return_value": "sent"}) for _ in range(5)]
        self.assertEqual(len(pool.process(missions)), 5)

    def test_hidden_browser_loads_only_the_game(self):
        from missionchief import browser
        arguments = " ".join(browser.options_for(True, "https://www.leitstellenspiel.de").arguments)
        self.assertIn("MAP * ~NOTFOUND , EXCLUDE *.leitstellenspiel.de , EXCLUDE leitstellenspiel.de", arguments)
        self.assertEqual(browser.options_for(False, "https://www.leitstellenspiel.de").arguments, [])

    def test_modules_do_not_import_each_other_in_circles(self):
        import ast
        from missionchief import paths
        files = {p.stem: p for p in Path(paths.__file__).parent.glob("*.py")}
        uses = {}
        for name, path in files.items():
            found = [n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.ImportFrom) and n.level]
            uses[name] = {m for n in found for m in ([n.module] if n.module else [a.name for a in n.names]) if m in files}
        while leaves := [n for n, needed in uses.items() if not needed & set(uses)]:
            for name in leaves:
                del uses[name]
        self.assertEqual(sorted(uses), [])  # what is left needs each other


class FleetTest(unittest.TestCase):
    def test_free_by_type_counts_status_1_and_2(self):
        from missionchief.fleet import free_by_type
        crew = {"assigned_personnel_count": 2}
        vehicles = [{"vehicle_type": 29, "fms_real": 2, **crew}, {"vehicle_type": 29, "fms_real": 3, **crew},
                    {"vehicle_type": 30, "fms_real": 1, **crew}, {"vehicle_type": 30, "fms_real": 6, **crew}]
        self.assertEqual(free_by_type(vehicles), {29: 1, 30: 1})

    def test_vehicle_without_tied_people_is_still_free(self):
        # the game offers these too and fills them from the station (seen live 27.12.2026)
        from missionchief.fleet import free_by_type
        vehicles = [{"vehicle_type": 32, "fms_real": 2, "assigned_personnel_count": 0},
                    {"vehicle_type": 32, "fms_real": 2, "assigned_personnel_count": None},
                    {"vehicle_type": 32, "fms_real": 2, "assigned_personnel_count": 1}]
        self.assertEqual(free_by_type(vehicles), {32: 3})

    def test_mission_credits_are_cached(self):
        from missionchief.fleet import load_mission_credits
        api = mock.Mock()
        api.get_json.return_value = [{"id": "194", "average_credits": 1000}, {"id": 5, "average_credits": None}]
        path = os.path.join(tempfile.mkdtemp(), "types.json")
        self.assertEqual(load_mission_credits(api, path, now=1000), {"194": 1000, "5": 0})
        load_mission_credits(api, path, now=2000)
        self.assertEqual(api.get_json.call_count, 1)

    def test_certain_patients_only_those_there_from_the_start(self):
        from missionchief.fleet import load_certain_patients
        api = mock.Mock()
        api.get_json.return_value = [
            {"id": 124, "additional": {"possible_patient_min": 2}},
            {"id": 14, "additional": {"possible_patient": 1}},
            {"id": 9, "additional": {"possible_patient_min": 3, "patient_at_end_of_mission": True}}]
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(load_certain_patients(api, os.path.join(folder, "types.json")), {"124": 2})

    def test_medical_types_and_cache_without_them(self):
        from missionchief.fleet import load_medical_types
        api = mock.Mock()
        ambulance, fire = {"filter_id": "ambulance_station_missions"}, {"filter_id": "firehouse_missions"}
        api.get_json.return_value = [{"id": "880", "requirements": {}, "additional": ambulance},
                                     {"id": "881", "requirements": {"mountain_atv": 1}, "additional": ambulance},
                                     {"id": "5", "requirements": {}, "additional": fire}]
        path = os.path.join(tempfile.mkdtemp(), "types.json")
        with open(path, "w", encoding="utf-8") as file:
            file.write('{"fetched": 1000, "credits": {}}')  # written by an older version
        self.assertEqual(load_medical_types(api, path, now=1001), {"880"})

    def test_idle_vehicles_are_not_bought_again(self):
        from missionchief.fleet import unserved_demand
        demand = {"NEA50": ([110, 111], 1), "FuStW": ([32], 3)}
        vehicles = [{"vehicle_type": 110, "fms_real": 2}, {"vehicle_type": 32, "fms_real": 2},
                    {"vehicle_type": 32, "fms_real": 4}]
        self.assertEqual(unserved_demand(demand, vehicles), {"FuStW": ([32], 3)})


if __name__ == "__main__":
    unittest.main()
