import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import test_training as tt
from missionchief import classroom_fill, course_fill
from missionchief import training_manager as tm

FREE = '<tr data-filterable-by="[]"><td>A</td><td>Verfügbar</td></tr>'


class Api(tt.FakeApi):
    """RW 1 with two NEF (4 seats, all need the course) and `people` untrained, free people."""
    people = 12

    def get_html(self, path):
        if path == "/buildings/1/personals":
            return FREE * self.people
        if path == "/buildings/1/schooling_personal_select":
            return "".join(tt.person(100 + i) for i in range(self.people))
        return super().get_html(path)


class ClassroomFillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(course_fill, "SMALL", 0)  # small courses start at once here
        patcher.start()
        self.addCleanup(patcher.stop)
        self.api = Api()
        self.manager = tm.TrainingManager(self.api, mock.Mock(**{"demand.return_value": {}}), dry_run=False, vehicle_types=tt.VEHICLE_TYPES)
        self.manager.pending, self.manager.credits = [], 5_000_000

    def fill(self, keep=0):
        with mock.patch.object(classroom_fill, "KEEP_FREE", keep), mock.patch.object(self.manager, "_save_pending"):
            return classroom_fill.ClassroomFill(self.manager, Path(self.tmp.name) / "fill.json").run(
                self.api.buildings(), self.api.vehicles(), [b for b in self.api.buildings() if b["building_type"] == 3])

    def picked(self):
        return [v for k, v in self.api.posts[0][1] if k == "personal_ids[]"] if self.api.posts else []

    def test_missing_crew_plus_one_spare_crew_once_per_interval(self):
        self.assertEqual(self.fill(), {"notarzt": 6})
        self.assertEqual(len(self.picked()), 6)
        self.assertEqual(self.fill(), {})
        self.assertEqual(len(self.api.posts), 1)

    def test_several_spare_crews_for_a_short_type(self):
        self.manager.shortages.demand.return_value = {"NEF": ([tt.NEF], 3)}
        self.api.people = 40
        self.assertEqual(self.fill(), {"notarzt": 4 + 2 * classroom_fill.CREWS_WHEN_SHORT})

    def test_spare_crew_only_from_surplus_people(self):
        self.api.people = 4  # exactly the seats of both vehicles
        self.assertEqual(self.fill(), {"notarzt": 4})

    def test_rooms_stay_free_for_a_sudden_shortage(self):
        self.fill(keep=2)  # the school has two rooms
        self.assertEqual(self.api.posts, [])

    def test_nobody_is_sent_to_two_courses(self):
        self.manager.people[1] = tm.parse_personnel("".join(tt.person(i) for i in range(8)))
        with mock.patch.object(self.manager, "_save_pending"):
            self.manager.start_courses({(3, "notarzt"): [(1, 5)], (3, "fwk"): [(1, 5)]},
                                       [b for b in self.api.buildings() if b["building_type"] == 3])
        ids = [v for _, fields in self.api.posts for k, v in fields if k == "personal_ids[]"]
        self.assertEqual((len(ids), len(set(ids))), (8, 8))

    def test_every_special_station_kind_has_a_school(self):
        for kind in (5, 15, 24, 25, 29):
            self.assertIn(kind, tm.CATEGORY_FOR_BUILDING)


if __name__ == "__main__":
    unittest.main()
