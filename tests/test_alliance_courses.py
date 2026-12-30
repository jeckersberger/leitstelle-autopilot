import unittest
from unittest import mock

from missionchief import alliance_courses
from missionchief.alliance_courses import join, parse_open, shortest_wait


def row(number, key="highway_police", free=4, price=0, seconds=600_000):
    return (f'<tr class="schooling_opened_table_searchable" data-education-key="{key}">'
            f'<td sortValue="x"><a class="btn btn-success" href="/schoolings/{number}">Polizei - Autobahnpolizei</a></td>'
            f'<td sortValue="{free}">{free}</td><td sortValue="{price}">{price} Credits</td>'
            f'<td sortValue="{seconds}" data-end-time="1"></td><td>Spieler</td></tr>')


def page(opened="", own=""):
    return f'<table id="schooling_own_table">{own}</table><table class="t" id="schooling_opened_table">{opened}</table>'


FORM = ('<select name="alliance[duration]"><option value="0">Direkt starten</option><option value="3600">1 Stunde</option>'
        '<option value="43200">12 Stunden</option></select><select name="alliance[cost]"><option value="100"></option></select>')
NEEDS = {(8, "highway_police"): [(1, 2), (2, 4)]}


class ParseTest(unittest.TestCase):
    def test_open_courses_cheapest_first_without_full_ones(self):
        courses = parse_open(page(row(1, price=500) + row(2) + row(3, free=0), own=row(9)))
        self.assertEqual([c["id"] for c in courses], ["2", "1"])
        self.assertEqual((courses[0]["free"], courses[1]["price"], courses[0]["days"]), (4, 500, 7))
        self.assertEqual(parse_open("<p>Derzeit ist kein Lehrgang offen.</p>"), [])

    def test_shortest_wait(self):
        self.assertEqual(shortest_wait(FORM), 3600)
        self.assertEqual(shortest_wait("<form></form>"), 0)


class JoinTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(alliance_courses.activity, "log")
        self.log = patcher.start()
        self.addCleanup(patcher.stop)
        self.accepted = True
        self.manager = mock.Mock(dry_run=False, pending=[], people={}, open_courses=parse_open(page(row(5))))
        self.manager._pick_people.side_effect = lambda bid, key, count, taken: [
            p for p in (f"{bid}-{i}" for i in range(9)) if p not in taken][:max(0, count)]
        self.manager._act.return_value = self.manager._can_spend.return_value = True
        self.manager.api.get_html.side_effect = lambda path: (
            page(own=row(5) if self.accepted else "") if path == "/schoolings" else f'<form action="{path}/education">')

    def test_takes_the_free_seats_and_leaves_the_rest(self):
        taken = set()
        self.assertEqual(join(self.manager, NEEDS, taken), {(8, "highway_police"): [(2, 2)]})
        fields = self.manager._act.call_args.kwargs["fields"]
        self.assertEqual([v for k, v in fields if k == "personal_ids[]"], ["1-0", "1-1", "2-0", "2-1"])
        self.assertEqual(taken, {"1-0", "1-1", "2-0", "2-1"})
        self.assertEqual([(p["building"], p["count"]) for p in self.manager.pending], [(1, 2), (2, 2)])

    def test_refused_by_the_game_the_need_stays(self):
        self.accepted = False
        self.assertEqual(join(self.manager, NEEDS, set()), NEEDS)
        self.assertEqual(self.manager.pending, [])
        self.assertEqual(self.log.call_args.args[0], "error")

    def test_other_course_or_too_expensive(self):
        self.assertEqual(join(self.manager, {(1, "gw_oel"): [(1, 1)]}, set()), {(1, "gw_oel"): [(1, 1)]})
        self.manager.open_courses = parse_open(page(row(5, price=500)))
        self.manager._can_spend.return_value = False
        self.assertEqual(join(self.manager, NEEDS, set()), NEEDS)
        self.manager._act.assert_not_called()

    def test_trial_run_sends_nothing_to_check(self):
        self.manager.dry_run = True
        join(self.manager, NEEDS, set())
        self.assertEqual(self.manager.pending, [])


if __name__ == "__main__":
    unittest.main()
