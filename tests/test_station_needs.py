import json
import unittest

from missionchief import station_needs, station_upgrades
from missionchief.paths import VEHICLES_FILE

TYPES = {int(k): v for k, v in json.loads(VEHICLES_FILE.read_text(encoding="utf-8")).items()}


def houses(fire=0, rescue=0, police=0, level=0, people=30):
    kinds = [0] * fire + [2] * rescue + [6] * police
    return [{"id": i, "building_type": k, "level": level, "personal_count": people} for i, k in enumerate(kinds)]


def car(building, kind):
    return {"building_id": building, "vehicle_type": kind}


class StationNeedsTest(unittest.TestCase):
    def needed(self, **stations):
        return {options[0]: n for _, options, n, _ in station_needs.basics(houses(**stations), [])}

    def test_more_stations_need_more_kinds(self):
        self.assertEqual(self.needed(fire=1), {0: 2})
        self.assertEqual(self.needed(fire=2), {0: 4, 3: 1})
        self.assertEqual(self.needed(fire=3, police=1, rescue=1), {0: 6, 28: 2, 32: 2, 3: 1, 30: 1, 2: 1})
        self.assertLessEqual({5, 10, 11}, set(self.needed(fire=10)))

    def test_similar_vehicles_count_as_well(self):
        town = houses(fire=1)
        self.assertEqual(station_needs.missing(town, [car(0, 23), car(0, 90)]), [])
        self.assertEqual(station_needs.coverage(town, [car(0, 23)]), 0.5)

    def test_type_the_station_has_people_for(self):
        for people, expected in ((9, 0), (6, 89), (3, 23), (0, 23)):
            plan, _ = station_needs.assign(houses(fire=1, people=people), [], TYPES)
            self.assertEqual(plan, {0: expected})

    def test_vehicle_without_a_parking_space_and_space_without_a_need(self):
        town = houses(fire=1)
        plan, no_space = station_needs.assign(town, [car(0, 0)], TYPES)
        self.assertEqual((plan, no_space), ({}, [(station_needs.FIRE, [0, 89, 23])]))
        town[0]["level"] = 2
        self.assertEqual(station_needs.assign(town, [car(0, 0), car(0, 0)], TYPES), ({0: 0}, []))

    def test_free_spaces_get_what_is_scarce(self):
        town = houses(fire=3, level=5)
        cars = [car(0, 0)] * 12 + [car(1, 30)] * 3 + [car(1, 3)] * 3 + [car(1, 2)]
        plan, no_space = station_needs.assign([b for b in town], cars, TYPES)
        self.assertEqual((plan[2], no_space), (2, []))  # one DLK 23, but plenty of the others

    def test_kind_that_stands_idle_is_not_bought_for_a_free_space(self):
        town = houses(fire=1, level=5)
        for idle, plan in ((1, {0: 0}), (2, {})):  # one of four free: buy; two of four: build a station instead
            cars = [{**car(0, 0), "fms_real": 2 if i < idle else 4} for i in range(4)] + [{**car(0, 0), "fms_real": 6}]
            self.assertEqual(station_needs.assign(town, cars, TYPES)[0], plan)

    def test_switched_off_station_gets_nothing(self):
        town = [{**b, "enabled": False} for b in houses(fire=1)]
        self.assertEqual(station_needs.assign(town, [], TYPES)[0], {})

    def test_tables_fit_the_game_and_the_extensions(self):
        self.assertLessEqual({i for _, options, counted, *_ in station_needs.BASICS for i in {*options, *counted}}, set(TYPES))
        self.assertLessEqual(set(station_needs.EXTENSION_FROM), {name for _, name, _, _ in station_upgrades.EXTENSIONS})


if __name__ == "__main__":
    unittest.main()
