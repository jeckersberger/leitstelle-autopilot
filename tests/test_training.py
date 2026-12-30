"""Offline tests for TrainingManager and ShortageTracker (fake game API, no browser)."""
import os
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from missionchief import activity  # noqa: E402

_tmp = tempfile.mkdtemp()
activity.LOG_FILE = os.path.join(_tmp, "activity.jsonl")
activity.STATE_FILE = os.path.join(_tmp, "state.json")

from missionchief import balance, training_manager as tm  # noqa: E402
from missionchief.shortage_tracker import ShortageTracker  # noqa: E402

from missionchief import classroom_fill, course_fill, special_vehicles, station_builder, vehicle_buyer  # noqa: E402
from pathlib import Path  # noqa: E402

special_vehicles.PLANS_FILE = Path(_tmp) / "plans.json"  # never touch the real files of the bot
station_builder.BUILDS_FILE = Path(_tmp) / "builds.json"
classroom_fill.STATE_FILE = Path(_tmp) / "fill.json"
course_fill.WAITING_FILE = Path(_tmp) / "waiting.json"
vehicle_buyer.PURCHASES_FILE = Path(_tmp) / "purchases.json"
tm.PENDING_FILE = os.path.join(_tmp, "pending.json")
tm.LAST_RUN_FILE = os.path.join(_tmp, "last_run.txt")
tm.area_map.AREA_FILE = os.path.join(_tmp, "area.json")
tm.StationBuilder.__init__.__globals__["build_zone"].ZONE_FILE = os.path.join(_tmp, "zone.json")

NEF, LF = 29, 0
VEHICLE_TYPES = {
    NEF: {"caption": "NEF", "staff": {"min": 1, "max": 2,
                                      "training": {"Feuerwehr": {"notarzt": {"all": True}},
                                                   "Rettungsdienst": {"notarzt": {"all": True}}}}},
    LF: {"caption": "LF 20", "staff": {"min": 1, "max": 9}},
}


def person(pid, notarzt=False, disabled=False, other=False):
    return (f'<input type="checkbox" name="personal_ids[]" value="{pid}" class="schooling_checkbox" '
            f'notarzt="{"true" if notarzt else "false"}" fwk="{"true" if other else "false"}"'
            f'{" disabled" if disabled else ""}>')


SCHOOL_HTML = ('<form action="/buildings/900/education" method="post">'
               '<select name="building_rooms_use"><option value="1">1</option><option value="2">2</option></select>'
               '<select name="education_select"><option value="">Wähle</option>'
               '<option value="notarzt:9">Notarzt-Ausbildung (7 Tage)</option>'
               '<option value="fwk:6">Feuerwehrkran Lehrgang (3 Tage)</option></select></form>')


def setUpModule():
    """These tests are about a large account although theirs is tiny; the start has its own, see test_first_stations.py."""
    patcher = unittest.mock.patch.multiple(tm.first_stations, FIRST_STATIONS=0, SAVING_STATIONS=0)
    small = unittest.mock.patch.object(course_fill, "SMALL", 0)  # only one test is about waiting
    for p in (patcher, small):
        p.start()
        unittest.addModuleCleanup(p.stop)


class FakeApi:
    earned, spent = 90_000_000, 0  # today

    extra_staff = ""

    def __init__(self, credits=5_000_000, school_html=SCHOOL_HTML):
        self.posts, self.gets = [], []
        self._credits = credits
        self.school_html = school_html
        self._buildings = [
            {"id": 1, "building_type": 2, "caption": "RW 1", "personal_count": 10, "latitude": 49.0, "longitude": 11.0},
            {"id": 2, "building_type": 0, "caption": "FW 2", "personal_count": 3, "latitude": 49.1, "longitude": 11.1},
            {"id": 900, "building_type": 3, "caption": "Rettungsschule", "extensions": [], "latitude": 49, "longitude": 11},
        ]
        self._vehicles = [{"building_id": 1, "vehicle_type": NEF}, {"building_id": 1, "vehicle_type": NEF},
                          {"building_id": 2, "vehicle_type": LF}]

    def credits(self):
        return self._credits

    def buildings(self):
        return self._buildings

    def vehicles(self):
        return self._vehicles

    def get_html(self, path):
        if path == "/buildings/1/schooling_personal_select":
            # 2 NEF need 4 trained people; 1 is trained, 1 is busy, 1 has another training
            return person(10, notarzt=True) + person(11) + person(12, other=True) + person(13, disabled=True) + person(14)
        if path == "/buildings/1/personals":
            return '<tr data-filterable-by="[&quot;notarzt&quot;]"><td>A</td><td>Verfügbar</td></tr>' + self.extra_staff
        if path == "/buildings/900":
            return self.school_html
        if path == balance.DAY_PAGE:
            day = time.strftime("%d.%m.%Y")
            return f"<tr><td>0</td><td>-{self.spent}</td><td>{self.earned}</td><td>{day}</td></tr>"
        return ""

    def post(self, path, fields=None):
        self.posts.append((path, fields))
        return True, {"status": 200}

    def request(self, path, method="GET", fields=None):
        self.gets.append(path)
        return {"status": 200, "text": ""}


def tracker_with(label, ids, amount):
    t = ShortageTracker(path=os.path.join(_tmp, "short.json"))
    t.report("m1", {label: (ids, amount)})
    t.sample(now=1000)
    return t


class ParsingTest(unittest.TestCase):
    def test_trainings_for_uses_full_crew_when_all_must_be_trained(self):
        self.assertEqual(tm.trainings_for(VEHICLE_TYPES[NEF], "Rettungsdienst"), {"notarzt": 2})
        self.assertEqual(tm.trainings_for(VEHICLE_TYPES[LF], "Feuerwehr"), {})

    def test_parse_personnel(self):
        people = tm.parse_personnel(person(1, notarzt=True) + person(2, disabled=True))
        self.assertEqual([(p["id"], p["disabled"], p["trainings"]) for p in people],
                         [("1", False, {"notarzt"}), ("2", True, set())])

    def test_parse_school(self):
        free, courses = tm.parse_school(SCHOOL_HTML)
        self.assertEqual(free, 2)
        self.assertEqual(courses["notarzt"], ("notarzt:9", 7))


class ShortageTrackerTest(unittest.TestCase):
    def test_peak_is_concurrent_sum_and_forgets_finished(self):
        t = ShortageTracker(path=os.path.join(_tmp, "s2.json"))
        t.report("a", {"NEF": ([29], 2)})
        t.report("b", {"NEF": ([29], 3)})
        t.sample(now=10)
        t.forget(["a", "b"])
        t.sample(now=20)
        self.assertEqual(t.peaks()["NEF"], ([29], 5))


class DemandTest(unittest.TestCase):
    def test_single_spike_does_not_dominate_demand(self):
        t = ShortageTracker(path=os.path.join(_tmp, "s3.json"))
        for i in range(20):  # 19 cycles with 2 RTW missing, one MANV spike with 15
            t.report("a", {"RTW": ([28], 15 if i == 10 else 2)})
            t.sample(now=100 + i)
        self.assertEqual(t.peaks()["RTW"][1], 15)
        self.assertEqual(t.demand()["RTW"][1], 2)


class TrainingManagerTest(unittest.TestCase):
    def setUp(self):
        if os.path.exists(tm.PENDING_FILE):
            os.remove(tm.PENDING_FILE)

    def test_dry_run_does_not_block_real_course(self):
        api = FakeApi()
        self.manager(api, dry_run=True).run()
        self.manager(api).run()
        self.assertTrue([p for p in api.posts if p[0].endswith("/education")])

    def manager(self, api, dry_run=False, label=("NEF", [NEF], 2)):
        return tm.TrainingManager(api, tracker_with(*label), reserve=1_000_000, dry_run=dry_run,
                                  vehicle_types=VEHICLE_TYPES)

    def test_demand_counts_crew_minus_trained(self):
        api = FakeApi()
        demand = self.manager(api).training_demand(api.buildings(), api.vehicles())
        self.assertEqual(demand, {(3, "notarzt"): [(1, 3)]})  # 2 NEF x 2 crew - 1 trained

    def test_trained_people_in_their_vehicle_count_but_not_in_others(self):
        api = FakeApi()
        api._vehicles[0]["id"], api._vehicles[2]["id"] = 71, 72  # 71 = NEF, 72 = LF
        api.extra_staff = "".join(f'<tr data-filterable-by="[&quot;notarzt&quot;]"><td>B</td>'
                                  f'<td>Im Fahrzeug: <a href="/vehicles/{v}">x</a></td></tr>' for v in (71, 72))
        demand = self.manager(api).training_demand(api.buildings(), api.vehicles())
        self.assertEqual(demand, {(3, "notarzt"): [(1, 2)]})  # 4 needed - 1 free - 1 in the NEF

    def test_planned_vehicle_creates_demand_without_a_current_shortage(self):
        api = FakeApi()
        m = self.manager(api, label=("Löschfahrzeuge", [LF], 1))
        plan = {"building_id": 1, "vehicle_type": NEF, "planned": True}
        self.assertEqual(m.training_demand(api.buildings(), api.vehicles() + [plan]),
                         {(3, "notarzt"): [(1, 5)]})  # 3 NEF x 2 - 1 trained

    def test_no_demand_for_types_without_training(self):
        api = FakeApi()
        m = self.manager(api, label=("Löschfahrzeuge", [LF], 3))
        self.assertEqual(m.training_demand(api.buildings(), api.vehicles()), {})

    def test_starts_course_with_free_untrained_people_first(self):
        api = FakeApi()
        self.manager(api).run()
        path, fields = next(p for p in api.posts if p[0].endswith("/education"))
        self.assertEqual(path, "/buildings/900/education")
        ids = [v for k, v in fields if k == "personal_ids[]"]
        self.assertEqual(ids, ["11", "14", "12"])  # no busy (13) or already trained (10) people
        self.assertIn(("education_select", "notarzt:9"), fields)
        self.assertIn(("building_rooms_use", "1"), fields)

    @unittest.mock.patch.object(tm.alliance_courses, "shortest_wait", return_value=3600)
    def test_empty_seats_are_opened_to_the_alliance_a_full_course_starts_at_once(self, _):
        api = FakeApi()
        self.manager(api).run()
        fields = next(f for p, f in api.posts if p.endswith("/education"))
        self.assertIn(("alliance[duration]", "3600"), fields)
        self.assertIn(("alliance[cost]", "200"), fields)
        os.remove(tm.PENDING_FILE)
        self.assertIn(("alliance[duration]", "0"), self.course_with_a_second_station(50)[1])

    def course_with_a_second_station(self, people, **station):
        """Station 1 lacks three doctors; station 3 lacks nobody and has `people`. Returns the people of the first course."""
        api = FakeApi()
        api._buildings.append({"id": 3, "building_type": 2, "caption": "RW 3", "personal_count": people, "latitude": 49.0,
                               "longitude": 11.0, **station})
        api._vehicles.append({"building_id": 3, "vehicle_type": NEF})
        read = api.get_html
        doctors = '<tr data-filterable-by="[&quot;notarzt&quot;]"><td>A</td><td>Verfügbar</td></tr>' * 2
        pages = {"/buildings/3/personals": doctors, "/buildings/3/schooling_personal_select": "".join(person(i) for i in range(30, 50))}
        api.get_html = lambda path: pages.get(path) or read(path)
        manager = self.manager(api)
        manager.run()
        fields = next(f for p, f in api.posts if p.endswith("/education"))
        return [v for k, v in fields if k == "personal_ids[]"], fields, manager

    def test_empty_seats_go_to_spare_people_of_other_stations(self):
        ids, fields, manager = self.course_with_a_second_station(50)
        self.assertEqual(ids, ["11", "14", "12"] + [str(i) for i in range(30, 37)])
        self.assertIn(("building_rooms_use", "1"), fields)
        self.assertEqual({e["building"]: e["count"] for e in manager.pending}, {1: 3, 3: 7})

    def test_only_people_no_vehicle_needs_fill_a_course(self):
        self.assertEqual(self.course_with_a_second_station(4)[0][3:], ["30", "31"])  # the NEF there has two seats
        os.remove(tm.PENDING_FILE)
        self.assertEqual(len(self.course_with_a_second_station(50, building_type=0)[0]), 3)  # other school

    @unittest.mock.patch.object(course_fill, "SMALL", 5)
    def test_small_course_waits_for_company_but_not_forever(self):
        api, start = FakeApi(school_html=SCHOOL_HTML), time.time()
        for hours, courses in ((0, 0), (11, 0), (13, 1)):  # three people, a new bot each time
            with unittest.mock.patch.object(course_fill.time, "time", return_value=start + hours * 3600):
                self.manager(api).run()
            self.assertEqual(len([p for p in api.posts if p[0].endswith("/education")]), courses)
        waiting = [e["msg"] for e in activity.read_recent(200) if "wartet bis zu" in e["msg"]]
        self.assertEqual(len(waiting), 1)
        self.assertEqual(self.manager(api).start_courses({(3, "notarzt"): [(1, 3)]}, []), {3: 3})  # without a school it is a room
        self.assertEqual(course_fill.has_to_wait("full", 5), (False, True))

    def test_pending_course_is_not_started_twice(self):
        api = FakeApi()
        m = self.manager(api)
        m.run()
        api.posts.clear()
        m.run()
        self.assertFalse([p for p in api.posts if p[0].endswith("/education")])

    def test_dry_run_spends_nothing(self):
        api = FakeApi()
        self.manager(api, dry_run=True).run()
        self.assertEqual(api.posts, [])
        self.assertEqual(api.gets, [])

    @unittest.mock.patch.object(tm, "MIN_WAITING_FOR_CLASSROOM", 1)  # the fake demand is only 3 people
    def test_full_school_gets_classroom_but_not_below_reserve(self):
        no_rooms = SCHOOL_HTML.replace('<option value="1">1</option><option value="2">2</option>', "")
        api = FakeApi(school_html=no_rooms)
        self.manager(api).run()
        self.assertIn("/buildings/900/extension/credits/0?redirect_building_id=900", [p for p, _ in api.posts])

        poor = FakeApi(credits=1_200_000, school_html=no_rooms)
        self.manager(poor).run()
        self.assertFalse([p for p, _ in poor.posts if "/extension/" in p])

    def test_every_day_ends_with_a_profit(self):
        api = FakeApi()
        api.earned, api.spent = 1_000_000, 600_000
        m = self.manager(api)
        m.run()
        self.assertEqual(m.budget, 300_000)  # a tenth of the income always stays
        self.assertFalse(m._can_spend(300_001))
        with unittest.mock.patch.object(m, "_stands", return_value=True):
            self.assertTrue(m._act("station", "x", "/buildings", cost=200_000))
        self.assertFalse(m._can_spend(100_001))
        self.assertEqual([balance.left_to_spend(d) for d in (None, {"earned": 5, "spent": 9})], [0, 0])
        day = {"earned": 3_699_421, "spent": 1_000_000}
        self.assertEqual([balance.left_to_spend(day, keep) for keep in (0, 30, 90)], [2_699_421, 1_589_594, 0])
        m.keep_profit = 35  # the slider in the dashboard
        m.run()
        self.assertEqual(m.budget, 50_000)

    def test_hires_where_crew_is_missing(self):
        api = FakeApi()
        self.manager(api).run()
        self.assertIn("/buildings/2/hire_do/3", api.gets)  # LF needs 9, station has 3
        self.assertNotIn("/buildings/1/hire_do/3", api.gets)  # 2 NEF need 4, station has 10


class SchoolThresholdTest(unittest.TestCase):
    def manager(self, api):
        return tm.TrainingManager(api, tracker_with("NEF", [NEF], 2), reserve=1_000_000, dry_run=False,
                                  vehicle_types=VEHICLE_TYPES)

    def full_schools(self):
        return [{"id": 900, "building_type": 3, "caption": "RS", "extensions": [1, 2, 3]}]

    def test_no_new_school_for_a_few_people(self):
        api = FakeApi()
        m = self.manager(api)
        m.credits = 5_000_000
        m.add_capacity({3: tm.MIN_WAITING_FOR_SCHOOL - 1}, self.full_schools(), api.buildings())
        self.assertFalse([p for p, _ in api.posts if p == "/buildings"])

    def test_no_classroom_for_one_or_two_people(self):
        api = FakeApi()
        m = self.manager(api)
        m.credits = 5_000_000
        m.add_capacity({3: 2}, [{"id": 900, "building_type": 3, "caption": "RS", "extensions": []}], api.buildings())
        self.assertFalse([p for p, _ in api.posts if "/extension/" in p])

    def test_no_second_classroom_while_one_is_being_built(self):
        api = FakeApi()
        m = self.manager(api)
        m.credits = 5_000_000
        building = [{"id": 900, "building_type": 3, "caption": "RS", "extensions": [{"available": False}]}]
        m.add_capacity({3: 40}, building, api.buildings())
        self.assertEqual(api.posts, [])

    def test_last_run_survives_restart(self):
        api = FakeApi()
        self.manager(api).run()
        self.assertGreater(tm.TrainingManager.last_run(), 0)

    def test_new_school_for_a_long_queue(self):
        api = FakeApi()
        m = self.manager(api)
        m.credits = 5_000_000
        m.add_capacity({3: tm.MIN_WAITING_FOR_SCHOOL}, self.full_schools(), api.buildings())
        self.assertTrue([p for p, _ in api.posts if p == "/buildings"])


if __name__ == "__main__":
    unittest.main()
