import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import special_vehicles
from missionchief.special_vehicles import SpecialVehicles, course_seats, single_course
from missionchief.staff import parse_staff, usable_people
from missionchief.training_manager import load_vehicle_types
from missionchief.vehicle_buyer import VehicleBuyer
from tests.test_vehicle_buyer import station

HEIGHT = 33
COURSE = "gw_hoehenrettung"
TYPES = {HEIGHT: {"caption": "GW-Höhenrettung", "credits": 19500, "possibleBuildings": [0],
                  "staff": {"min": 1, "max": 3, "training": {"Feuerwehr": {COURSE: {"all": True}}}}}}
NEED = {"GW-Höhenrettung": ([HEIGHT], 1)}


def row(course=None, vehicle=None):
    where = f'Im Fahrzeug: <a href="/vehicles/{vehicle}">x</a>' if vehicle else "Verfügbar"
    names = f"&quot;{course}&quot;" if course else ""
    return f'<tr data-filterable-by="[{names}]"><td>N</td><td><span>{where}</span></td></tr>'


class CourseTest(unittest.TestCase):
    def test_only_types_whose_whole_crew_needs_one_course(self):
        types = load_vehicle_types()
        self.assertEqual(single_course(types[33]), "gw_hoehenrettung")
        for type_id in (57, 61, 81, 109):  # FwK, Polizeihubschrauber, MEK - ZF, MzGW SB
            self.assertTrue(single_course(types[type_id]))
        for type_id in (32, 97, 70):  # no course, mixed crew (ITW), trailer without seats
            self.assertIsNone(single_course(types[type_id]))


    def test_winch_helicopter_needs_both_courses(self):
        types = load_vehicle_types()
        self.assertEqual(course_seats(157, types[157]), {"rescue_helicopter_lift": 1, "notarzt": 1})
        self.assertEqual(next(iter(course_seats(156, types[156]))), "police_helicopter_lift")
        self.assertEqual(course_seats(97, types[97]), {})  # mixed crew of another type


class StaffTest(unittest.TestCase):
    def test_free_or_in_a_matching_vehicle(self):
        staff = parse_staff(row(COURSE) + row(COURSE, 7) + row(COURSE, 8) + row())
        self.assertEqual(len(staff), 4)
        self.assertEqual(len(usable_people(staff, COURSE, {7})), 2)


class WinchTest(unittest.TestCase):
    def test_bought_only_when_both_courses_are_there(self):
        types, manager = {157: load_vehicle_types()[157]}, mock.Mock(dry_run=False)
        manager._can_spend.return_value = manager._act.return_value = True
        link = '<a href="/buildings/1/vehicle/1/157/credits?building=1" class="btn">x</a>'
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(special_vehicles.activity, "log"):
            buyer = VehicleBuyer(manager, types, path=Path(folder) / "purchases.json")
            buyer._crew_new_vehicles = mock.Mock()
            special = SpecialVehicles(manager, types, path=Path(folder) / "plans.json", buyer=buyer)
            stations = [{**station(1, 5, 10), "level": 1}]
            special.plan_for_station(157, stations[0])
            for people, bought in ((row("rescue_helicopter_lift") * 2, 0), (row("rescue_helicopter_lift") + row("notarzt"), 1)):
                manager.api.get_html.side_effect = lambda path: people if path.endswith("/personals") else link
                self.assertEqual(special.buy_ready(stations, []), bought)


class SpecialVehicleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        log = mock.patch.object(special_vehicles.activity, "log")
        log.start()
        self.addCleanup(log.stop)
        self.manager = mock.Mock(dry_run=False)
        self.manager._can_spend.return_value = True
        self.manager._act.return_value = True
        self.staff = ""
        self.no_slot = set()
        self.manager.api.get_html.side_effect = self.page

    def page(self, path):
        building = path.split("/")[2]
        if path.endswith("/personals"):
            return self.staff
        return "" if int(building) in self.no_slot else \
            f'<a href="/buildings/{building}/vehicle/{building}/{HEIGHT}/credits?building={building}" class="btn">x</a>'

    def special(self):
        folder = Path(self.tmp.name)
        buyer = VehicleBuyer(self.manager, TYPES, path=folder / "purchases.json")
        buyer._crew_new_vehicles = mock.Mock()
        return SpecialVehicles(self.manager, TYPES, path=folder / "plans.json", buyer=buyer)

    def test_plan_survives_until_the_crew_is_trained_then_buys_once(self):
        stations = [station(1, 0, 10)]
        first = self.special()
        first.plan(NEED, stations, [])
        self.staff = row(COURSE) * 2 + row() * 5
        self.assertEqual(first.buy_ready(stations, []), 0)  # one trained person short

        later = self.special()
        later.plan({}, stations, [])  # shortage forgotten meanwhile, the plan is not
        self.staff = row(COURSE) * 3
        self.assertEqual(later.buy_ready(stations, []), 1)
        self.assertEqual(later.buy_ready(stations, []), 0)
        later.buyer._crew_new_vehicles.assert_called_once_with([(1, HEIGHT)], {HEIGHT: {COURSE: 3}})

        again = self.special()
        again.plan(NEED, stations, [])  # still measured as short, but just bought
        self.assertEqual(again.plans, [])

    def test_planned_vehicle_is_not_bought_while_enough_stand_idle(self):
        stations = [station(1, 0, 10)]
        special = self.special()
        special.plan(NEED, stations, [])
        self.staff = row(COURSE) * 3
        idle = [{"building_id": 9, "vehicle_type": HEIGHT, "fms_real": 2}] * 3
        self.assertEqual(special.buy_ready(stations, idle), 0)
        self.assertEqual(special.buy_ready(stations, idle[:2]), 1)

    def test_station_with_the_same_vehicle_first_and_a_free_slot_is_needed(self):
        stations = [station(1, 0, 50), station(2, 0, 50), station(3, 0, 50)]
        owned = [{"id": 5, "building_id": b, "vehicle_type": HEIGHT} for b in (2, 3)]
        self.no_slot = {2}
        special = self.special()
        special.plan(NEED, stations, owned)
        self.assertEqual([p["building"] for p in special.plans], [3])

    def test_crew_of_the_vehicles_already_there_is_not_spare(self):
        stations = [station(1, 0, 20)]
        own = [{"id": 7, "building_id": 1, "vehicle_type": HEIGHT, "fms_real": 2}]
        special = self.special()
        special.plan(NEED, stations, own)
        self.staff = row(COURSE) * 3  # they look free, but the parked vehicle needs them
        self.assertEqual(special.buy_ready(stations, own), 0)
        self.staff = row(COURSE, 7) * 3 + row(COURSE) * 3
        self.assertEqual(special.buy_ready(stations, own), 1)

    def test_open_plan_is_not_doubled(self):
        stations = [station(1, 0, 50), station(2, 0, 50)]
        special = self.special()
        special.plan(NEED, stations, [])
        special.plan(NEED, stations, [])
        self.assertEqual(len(special.plans), 1)

    def test_only_with_enough_people_and_inside_the_main_area(self):
        special = self.special()
        special.plan(NEED, [station(1, 0, 2)], [])
        self.assertEqual(special.plans, [])
        town = [station(i, 2, 0, lat=49.0 + i * 0.001) for i in range(10, 16)]
        special.plan(NEED, town + [station(1, 0, 50, lat=49.4)], [])
        self.assertEqual(special.plans, [])

    def test_parked_vehicle_without_a_crew_gets_trained_people(self):
        person = ('<tr id="personal_{0}" data-filterable-by="[&quot;%s&quot;]"><td>Verfügbar</td><td><a class="btn {1}" '
                  'href="/vehicles/7/zuweisungDo/{0}">x</a></td></tr>' % COURSE)
        page = person.format(1, "btn-warning") + person.format(2, "btn-success")
        self.manager.api.get_html.side_effect = lambda path: page
        self.manager.api.post.return_value = (True, {})
        parked = {"id": 7, "building_id": 1, "vehicle_type": HEIGHT, "fms_real": 2, "assigned_personnel_count": 0}
        special = self.special()
        self.assertEqual(special.crew_parked([{**parked, "fms_real": 6}, {**parked, "assigned_personnel_count": 1}]), 0)
        self.manager.dry_run = True
        self.assertEqual(special.crew_parked([parked]), 1)
        self.manager.api.post.assert_not_called()
        self.manager.dry_run = False
        self.assertEqual(special.crew_parked([parked]), 1)
        self.manager.api.post.assert_called_once_with("/vehicles/7/zuweisungDo/2")  # 1 belongs to another vehicle
        special.types = {HEIGHT: {**TYPES[HEIGHT], "staff": {**TYPES[HEIGHT]["staff"], "min": 2}}}
        self.assertEqual(special.crew_parked([parked]), 0)  # one is not enough to leave

    def test_trial_run_and_reserve_buy_nothing(self):
        self.staff = row(COURSE) * 3
        self.manager._can_spend.return_value = False
        special = self.special()
        special.plan(NEED, [station(1, 0, 10)], [])
        self.assertEqual(special.buy_ready([station(1, 0, 10)], []), 0)
        self.manager.dry_run = True
        special.path.unlink()
        self.special().plan(NEED, [station(1, 0, 10)], [])
        self.assertFalse(special.path.exists())


if __name__ == "__main__":
    unittest.main()
