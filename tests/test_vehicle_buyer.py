import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import vehicle_buyer
from missionchief.vehicle_buyer import VehicleBuyer, available_people, buy_link, free_personnel

TYPES = {
    32: {"caption": "FuStW", "credits": 5000, "staff": {"min": 1, "max": 2}, "possibleBuildings": [6, 19]},
    28: {"caption": "RTW", "credits": 5000, "staff": {"min": 1, "max": 2}, "possibleBuildings": [0, 2]},
    57: {"caption": "FwK", "credits": 30000, "staff": {"min": 1, "max": 2, "training": {"Feuerwehr": {"fwk": {}}}},
         "possibleBuildings": [0]},
}

BUY_PAGE = """
<a href="/buildings/7/vehicle/7/32/coins?building=7&amp;quantity=1" class="btn btn-success pay coins buy-vehicle-btn">25 Coins</a>
<a href="/buildings/7/vehicle/7/32/credits?building=7&amp;quantity=1" class="btn btn-success pay credits buy-vehicle-btn">5.000 Credits</a>
<a href="/buildings/7/vehicle/7/52/credits?building=7" class="btn btn-success pay credits buy-vehicle-btn disabled">13.000 Credits</a>
"""
ASSIGN_PAGE = """
<tr id="personal_1" data-filterable-by="[]" class=""> <td>Lina</td> <td></td>
 <td><span class="label label-success"><i>Verfügbar</i></span></td>
 <td><a class="btn btn-success" href="/vehicles/99/zuweisungDo/1">Fahrzeug zuweisen</a></td> </tr>
<tr id="personal_2" data-filterable-by="[]" class=""> <td>Ingo</td> <td></td>
 <td><span class="label label-default">Im Fahrzeug: <a href="/vehicles/5">FuStW</a></span></td>
 <td><a class="btn btn-success" href="/vehicles/99/zuweisungDo/2">Fahrzeug zuweisen</a></td> </tr>
<tr id="personal_3" data-filterable-by="[&quot;Dienstgruppenleitung&quot;]" class=""> <td>Leonie</td> <td>DGL</td>
 <td><span class="label label-success"><i>Verfügbar</i></span></td>
 <td><a class="btn btn-success" href="/vehicles/99/zuweisungDo/3">Fahrzeug zuweisen</a></td> </tr>
<tr id="personal_4" data-filterable-by="[]" class=""> <td>Melanie</td> <td></td>
 <td><span class="label label-success"><i>Verfügbar</i></span></td>
 <td><a class="btn btn-success" href="/vehicles/99/zuweisungDo/4">Fahrzeug zuweisen</a></td> </tr>
"""


def station(bid, btype, people, lat=49.0, lng=11.0):
    return {"id": bid, "building_type": btype, "caption": f"Wache {bid}", "personal_count": people,
            "latitude": lat, "longitude": lng, "enabled": True}


class ParseTest(unittest.TestCase):
    def test_credits_link_only_when_button_is_active(self):
        self.assertEqual(buy_link(BUY_PAGE, 32), "/buildings/7/vehicle/7/32/credits?building=7&quantity=1")
        self.assertIsNone(buy_link(BUY_PAGE, 52))  # disabled: no slot / extension missing
        self.assertIsNone(buy_link(BUY_PAGE, 28))  # not offered

    def test_never_coins(self):
        self.assertNotIn("coins", buy_link(BUY_PAGE, 32))

    def test_available_people_untrained_first_and_not_seated(self):
        self.assertEqual(available_people(ASSIGN_PAGE),
                         ["/vehicles/99/zuweisungDo/1", "/vehicles/99/zuweisungDo/4", "/vehicles/99/zuweisungDo/3"])

    def test_free_personnel_reserves_all_seats_not_only_tied_people(self):
        types = {30: {"staff": {"min": 1, "max": 9}}}
        vehicles = [{"building_id": 1, "vehicle_type": 30, "assigned_personnel_count": 1},
                    {"building_id": 1, "vehicle_type": 30, "assigned_personnel_count": 1, "max_personnel_override": 5}]
        self.assertEqual(free_personnel([station(1, 0, 20)], vehicles, types), {1: 6})

    def test_free_personnel_subtracts_people_in_vehicles(self):
        buildings = [station(1, 6, 46), station(2, 6, 2)]
        vehicles = [{"building_id": 1, "assigned_personnel_count": 1},
                    {"building_id": 2, "assigned_personnel_count": 2},
                    {"building_id": 2, "assigned_personnel_count": None}]
        self.assertEqual(free_personnel(buildings, vehicles), {1: 45, 2: 0})


class BuyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        no_wait = mock.patch.object(vehicle_buyer, "CREW_CHECK_DELAY", 0)
        no_wait.start()
        self.addCleanup(no_wait.stop)
        self.manager = mock.Mock(dry_run=False)
        self.manager._can_spend.return_value = True
        self.manager._act.return_value = True
        self.api = self.manager.api
        self.api.get_html.side_effect = lambda path: BUY_PAGE.replace("/7/", f"/{path.split('/')[2]}/") \
            .replace("building=7", f"building={path.split('/')[2]}") if path.endswith("/vehicles/new") else ""
        self.api.vehicles.return_value = []
        self.buyer = VehicleBuyer(self.manager, TYPES, path=Path(self.tmp.name) / "p.json")

    def tearDown(self):
        self.tmp.cleanup()

    def bought_at(self):
        return [c.kwargs["building"] for c in self.manager._act.call_args_list]

    def test_only_stations_with_a_full_crew_of_free_people(self):
        buildings = [station(1, 6, 1), station(2, 6, 5)]  # station 1: one person, FuStW needs two
        self.buyer.run({"FuStW": ([32], 1)}, buildings, [])
        self.assertEqual(self.bought_at(), [2])

    def test_never_outside_the_main_area(self):
        town = [station(i, 2, 0, lat=49.0 + i * 0.001) for i in range(10, 16)]
        far = station(2, 6, 50, lat=49.4)
        self.assertEqual(self.buyer.run({"FuStW": ([32], 1)}, town + [far], []), 0)
        self.assertEqual(self.buyer.run({"FuStW": ([32], 1)}, town + [far, station(3, 6, 5)], []), 1)
        self.assertEqual(self.bought_at(), [3])

    def test_people_bound_to_the_vehicle_count_and_are_never_clicked_again(self):
        bound = ASSIGN_PAGE.replace('btn btn-success" href="/vehicles/99/zuweisungDo/1"',
                                    'btn btn-default btn-assigned" href="/vehicles/99/zuweisungDo/1"')
        self.assertEqual(vehicle_buyer.crew_on_page(bound, 99), 1)
        self.assertNotIn("/vehicles/99/zuweisungDo/1", available_people(bound))

    def test_people_bound_to_another_vehicle_stay_there(self):
        other = ASSIGN_PAGE.replace('btn btn-success" href="/vehicles/99/zuweisungDo/1"',
                                    'btn btn-warning" href="/vehicles/99/zuweisungDo/1"')
        self.assertNotIn("/vehicles/99/zuweisungDo/1", available_people(other))

    def test_course_filter_for_the_crew(self):
        self.assertEqual(available_people(ASSIGN_PAGE, "Dienstgruppenleitung"), ["/vehicles/99/zuweisungDo/3"])

    def test_free_people_are_used_up_by_purchases(self):
        buildings = [station(2, 6, 4)]  # four free people = two FuStW
        self.buyer.run({"FuStW": ([32], 5)}, buildings, [])
        self.assertEqual(self.bought_at(), [2, 2])

    def test_people_in_class_are_not_free(self):
        buy_page, in_class = self.api.get_html.side_effect, {1: 4, 2: 1}
        self.api.get_html.side_effect = lambda path: '<td>Im Unterricht: <a href="/schoolings/1">Notarzt</a></td>' \
            * in_class[int(path.split("/")[2])] if path.endswith("/personals") else buy_page(path)
        self.buyer.run({"FuStW": ([32], 5)}, [station(1, 6, 5), station(2, 6, 5)], [])
        self.assertEqual(self.bought_at(), [2, 2])  # one person is left at station 1, four at station 2

    def test_nothing_when_nobody_is_free(self):
        buildings = [station(2, 6, 2)]
        vehicles = [{"building_id": 2, "vehicle_type": 32, "assigned_personnel_count": 2}]
        self.assertEqual(self.buyer.run({"FuStW": ([32], 3)}, buildings, vehicles), 0)
        self.manager._act.assert_not_called()

    def test_types_with_special_training_are_not_bought(self):
        self.assertEqual(self.buyer.run({"FwK": ([57], 3)}, [station(3, 0, 50)], []), 0)

    def test_recent_purchases_count_against_the_demand(self):
        buildings = [station(2, 6, 20)]
        self.buyer.run({"FuStW": ([32], 2)}, buildings, [])
        again = VehicleBuyer(self.manager, TYPES, path=self.buyer.path)
        self.manager._act.reset_mock()
        again.run({"FuStW": ([32], 2)}, buildings, [])
        self.manager._act.assert_not_called()  # the two bought before still cover the demand

    def test_reserve_stops_buying(self):
        self.manager._can_spend.return_value = False
        self.assertEqual(self.buyer.run({"FuStW": ([32], 2)}, [station(2, 6, 20)], []), 0)

    def test_no_link_when_slot_is_missing(self):
        self.api.get_html.side_effect = lambda path: BUY_PAGE.replace("credits buy-vehicle-btn\"", "credits buy-vehicle-btn disabled\"")
        self.assertEqual(self.buyer.run({"FuStW": ([32], 1)}, [station(7, 6, 20)], []), 0)

    def _run_with_assign_page(self, page):
        self.api.vehicles.return_value = [{"id": 99, "building_id": 2, "vehicle_type": 32,
                                           "assigned_personnel_count": 0, "caption": "FuStW 3"}]
        pages = {"/vehicles/99/zuweisung": page}
        self.api.get_html.side_effect = lambda path: pages.get(path) or BUY_PAGE.replace("/7/", "/2/")
        self.api.post.return_value = (True, {})
        with mock.patch.object(vehicle_buyer.activity, "log") as log, mock.patch.object(vehicle_buyer.time, "sleep"):
            self.buyer.run({"FuStW": ([32], 1)}, [station(2, 6, 10)], [])
        return log

    def test_crew_assigned_by_the_game_is_left_alone(self):
        crewed = ASSIGN_PAGE.replace('<span class="label label-success"><i>Verfügbar</i></span>',
                                     '<span class="label label-default">Im Fahrzeug: <a href="/vehicles/99">FuStW</a></span>', 2)
        log = self._run_with_assign_page(crewed)
        self.api.post.assert_not_called()
        self.assertIn("2/2", log.call_args_list[-1].args[1])

    def test_missing_seats_are_filled_by_post(self):
        self._run_with_assign_page(ASSIGN_PAGE)  # nobody on board yet
        posted = [c.args[0] for c in self.api.post.call_args_list]
        self.assertEqual(posted, ["/vehicles/99/zuweisungDo/1", "/vehicles/99/zuweisungDo/4"])

    def test_dry_run_buys_nothing_for_real(self):
        self.manager.dry_run = True
        self.buyer.run({"FuStW": ([32], 1)}, [station(2, 6, 10)], [])
        self.api.vehicles.assert_not_called()  # no crew assignment
        self.assertFalse(self.buyer.path.exists())


if __name__ == "__main__":
    unittest.main()
