import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import mission_manager as mm, special_vehicles, vehicle_buyer
from missionchief.alliance_needs import AllianceNeeds, gaps, with_own
from missionchief.capacity import AMOUNT_LABELS, CapacityNeeds
from missionchief.alliance_missions import Spare
from missionchief.mission import Mission, vehicle_manager
from missionchief.special_vehicles import SpecialVehicles, single_course
from missionchief.training_manager import load_vehicle_types
from missionchief.unknown import in_missing_text
from missionchief.vehicle_buyer import VehicleBuyer, trained_seats
from tests.test_vehicle_buyer import station

CAPTIONS = {187: "TLF 3000 W", 190: "GW-Waldbrand", 28: "RTW"}
FIELD_FIRE = {"TLF-W": ([187, 188], 3), "GW-Waldbrand": ([190], 1)}
GW, MTW, TRAILER = 171, 173, 174  # GW-TeSi, MTW-TeSi, Anh TeSi


class GapTest(unittest.TestCase):
    def test_one_mission_counts_not_the_sum(self):
        self.assertEqual(gaps([FIELD_FIRE] * 5, {}, CAPTIONS),
                         {"TLF 3000 W": ([187, 188], 3), "GW-Waldbrand": ([190], 1)})

    def test_owned_vehicles_are_taken_off(self):
        self.assertEqual(gaps([FIELD_FIRE] * 5, {188: 2, 190: 1}, CAPTIONS), {"TLF 3000 W": ([187, 188], 1)})

    def test_several_missions_must_ask_for_that_many(self):
        self.assertEqual(gaps([FIELD_FIRE], {}, CAPTIONS), {})
        more = {"TLF-W": ([187, 188], 8)}
        self.assertEqual(gaps([FIELD_FIRE, more], {}, CAPTIONS), {"TLF 3000 W": ([187, 188], 3)})

    def test_mass_casualties_are_left_to_the_alliance(self):
        self.assertEqual(gaps([{"RTW": ([28], 60)}] * 3, {28: 20}, CAPTIONS), {})

    def test_measured_only_while_the_fleet_is_known(self):
        with tempfile.TemporaryDirectory() as tmp:
            needs = AllianceNeeds(Path(tmp) / "a.json", captions=CAPTIONS)
            needs.sample([FIELD_FIRE] * 2, None, now=100)
            self.assertEqual(needs.demand(), {})
            needs.sample([FIELD_FIRE] * 2, {}, now=100)
            again = AllianceNeeds(Path(tmp) / "a.json", captions=CAPTIONS)
            self.assertEqual(again.demand()["TLF 3000 W"], ([187, 188], 3))

    def test_own_shortages_first(self):
        merged = with_own({"RTW": ([28], 1), "GW-Waldbrand": ([190], 1)}, {"TLF 3000 W": ([187], 9), "GW-Waldbrand": ([190], 2)})
        self.assertEqual(list(merged.items()), [("RTW", ([28], 1)), ("GW-Waldbrand", ([190], 2)), ("TLF 3000 W", ([187], 9))])


class ManagerTest(unittest.TestCase):
    def test_only_red_alliance_missions_that_are_running(self):
        def mission(**values):
            return mock.Mock(**{"alliance": True, "list_state": "red", "starts_at": None,
                                "list_missing": "Fehlende Fahrzeuge: 1 GW-Waldbrand", **values})
        manager = mm.MissionManager(mock.Mock())
        manager.shortages, manager.alliance_needs, manager.fleet = mock.MagicMock(), mock.MagicMock(), {190: 0}
        manager.missions = {str(i): m for i, m in enumerate(
            [mission(), mission(alliance=False), mission(list_state="yellow"), mission(list_missing="")])}
        with mock.patch.object(mm.activity, "set_state"), mock.patch.object(mm.planned, "can_wait", return_value=False):
            manager._sample_shortages()
            manager.alliance_needs.sample.assert_called_with([{"GW-Waldbrand": ([190], 1)}], {190: 0})
            manager.help_alliance = False  # switched off: nothing is bought for them
            manager._sample_shortages()
            manager.alliance_needs.sample.assert_called_with([], {190: 0})


class HopelessTest(unittest.TestCase):
    @staticmethod
    def mission(missing, joined=True, status="error", **values):
        m = Mission(mock.Mock(), "1")
        m.alliance, m.joined, m.last_status, m.list_state, m.list_missing = True, joined, status, "red", missing
        for key, value in values.items():
            setattr(m, key, value)
        return m

    def test_not_opened_when_nothing_may_be_given_away(self):
        def hopeless(missing, spare, joined=True):
            return mm.is_hopeless(self.mission(missing, joined), {0: 9, 32: 9}, spare=Spare(spare, spare))
        self.assertTrue(hopeless("Fehlende Fahrzeuge: 1 FuStW", {0: 4}))  # patrol cars are free, but for own missions
        self.assertFalse(hopeless("Fehlende Fahrzeuge: 1 FuStW", {32: 1}))
        self.assertFalse(hopeless("Fehlende Fahrzeuge: 3 TLF-W, 1 FuStW", {32: 1}))
        water = "Fehlende Fahrzeuge: 1 GW-Waldbrand\nUns fehlt: 200 l. Wasser"
        self.assertFalse(hopeless(water, {0: 4}))  # a fire engine brings water
        self.assertTrue(hopeless(water, {32: 4}))
        self.assertFalse(hopeless("Fehlende Fahrzeuge: 1 FuStW", {}, joined=False))  # a fire engine goes there
        self.assertFalse(hopeless("Fehlende Fahrzeuge: 1 Raumschiff", {}))
        self.assertFalse(mm.is_hopeless(self.mission("Fehlende Fahrzeuge: 1 FuStW"), {32: 9}))  # stock unknown

    def test_nearly_finished_ones_first_and_failed_ones_take_turns(self):
        big = self.mission("Fehlende Fahrzeuge: 13 L\u00f6schfahrzeuge (LF), 2 ELW 1", status="sent")
        small = self.mission("Fehlende Fahrzeuge: 1 FuStW\nUns fehlt: 9000 l. Wasser", status="sent")
        failed, older = (self.mission("Fehlende Fahrzeuge: 1 FuStW", next_check=t) for t in (9, 5))
        new = self.mission("", joined=False, status=None)
        with mock.patch.object(mm.planned, "can_wait", return_value=False):
            due, _ = mm.select_due([failed, big, older, small, new], 10, 15, {0: 9, 32: 9}, spare=Spare({0: 9, 32: 9}))
        self.assertEqual(due, [new, small, big, older, failed])


class NewNamesTest(unittest.TestCase):
    def test_names_from_event_missions(self):
        self.assertEqual(vehicle_manager.getID("TLF-W"), [187, 188])
        self.assertEqual(vehicle_manager.getID("MTW FGr K"), [148])

    def test_list_text_without_line_breaks(self):
        m = Mission(mock.Mock(), "1")
        m.list_news("Fehlende Fahrzeuge: 3 TLF-W, 1 GW-WaldbrandFehlendes Personal: 1 FeuerwehrmannUns fehlt: 200 l. Wasser", "")
        self.assertEqual({k: n for k, (_, n) in mm.list_needs(m).items()}, {"TLF-W": 3, "GW-Waldbrand": 1})

    def test_hazmat_people(self):
        text = "Fehlendes Personal: 3 Personen mit GW-Gefahrgut-Ausbildung"
        ids, amount, weight = CapacityNeeds().parse(text)["Gefahrgut-Personal"]
        self.assertEqual((ids, amount, weight(27, "1")), ([27], 3, 3))
        self.assertIn("Gefahrgut-Personal", AMOUNT_LABELS)
        self.assertEqual(CapacityNeeds().parse("Fehlende Fahrzeuge: 1 GW-Gefahrgut\n" + text), {})
        self.assertEqual(in_missing_text(text, vehicle_manager.getID), [])


class PartlyTrainedCrewTest(unittest.TestCase):
    def setUp(self):
        self.types = load_vehicle_types()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for module in (special_vehicles, vehicle_buyer):
            patch = mock.patch.object(module.activity, "log")
            patch.start()
            self.addCleanup(patch.stop)
        self.manager = mock.Mock(dry_run=False)
        self.manager._can_spend.return_value = self.manager._act.return_value = True
        self.manager.api.get_html.side_effect = lambda path: "".join(
            f'<a href="/buildings/1/vehicle/1/{i}/credits?building=1" class="btn">x</a>' for i in (GW, MTW, TRAILER, 187))
        self.buyer = VehicleBuyer(self.manager, self.types, path=self.folder / "purchases.json")
        self.buyer._crew_new_vehicles = mock.Mock()

    def test_people_that_need_the_course(self):
        self.assertEqual([trained_seats(self.types[i]) for i in (GW, MTW, 103, 32)], [5, 1, 1, 0])
        self.assertEqual(single_course(self.types[MTW]), "disaster_response_technology")
        self.assertIsNone(single_course(self.types[TRAILER]))

    def test_one_trained_person_is_enough_for_the_mtw(self):
        special = SpecialVehicles(self.manager, self.types, path=self.folder / "plans.json", buyer=self.buyer)
        special.plan({"MTW-TeSi": ([MTW], 1)}, [station(1, 12, 10)], [])
        with mock.patch.object(special, "_spare_trained", return_value=1):
            self.assertEqual(special.buy_ready([station(1, 12, 10)], []), 1)

    def test_idle_vehicles_do_not_stop_a_purchase_for_the_alliance(self):
        special = SpecialVehicles(self.manager, self.types, path=self.folder / "plans.json", buyer=self.buyer)
        need, idle = {"TLF 3000 W": ([187], 1)}, [{"building_id": 9, "vehicle_type": 187, "fms_real": 2}] * 3
        special.plan(need, [station(1, 0, 10)], [])
        with mock.patch.object(special, "_spare_trained", return_value=3):
            self.assertEqual(special.buy_ready([station(1, 0, 10)], idle), 0)
            self.assertEqual(special.buy_ready([station(1, 0, 10)], idle, need), 1)

    def test_trailer_only_where_its_towing_vehicle_stands(self):
        need, stations = {"Anh TeSi": ([TRAILER], 2)}, [station(1, 12, 5)]
        truck, trailer = ({"id": i, "building_id": 1, "vehicle_type": i} for i in (GW, TRAILER))
        self.assertEqual(self.buyer.run(need, stations, []), 0)
        self.assertEqual(self.buyer.run(need, stations, [{**truck, "planned": True}]), 0)
        self.assertEqual(self.buyer.run(need, stations, [truck, trailer]), 0)
        self.assertEqual(self.buyer.run(need, stations, [truck]), 1)  # its crew is on the truck, nobody else is needed


if __name__ == "__main__":
    unittest.main()
