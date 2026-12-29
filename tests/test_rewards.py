import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import rewards
from missionchief.rewards import Rewards, advent_door, claim_all_tasks_form, daily_bonus_form

DAILY = """
<form class="button_to" method="post" action="/daily_bonuses/collect?day=1"><div>Tag: 1</div></form>
<form class="button_to" method="post" action="/daily_bonuses/collect?day=2">
  <input type="hidden" name="authenticity_token" value="abc">
  <div>Tag: 2</div><button class="btn btn-success collect-button" type="submit">8.000 Credits erhalten</button>
</form>
<form class="button_to" method="post" action="/daily_bonuses/collect?day=3"><div>Tag: 3</div></form>
"""
DAILY_TAKEN = DAILY.replace('class="btn btn-success collect-button"', 'class="btn"')

CALENDAR = """
<a class="btn  btn-block btn-lg btn-adventskalender" href="/event-calendar/20">20. Dezember</a>
<a class="btn  btn-block btn-lg btn-success" href="/event-calendar/21">21. Dezember</a>
<a class="btn  btn-block btn-lg btn-adventskalender" href="/event-calendar/22">22. Dezember</a>
"""
DOOR = "<h1>Adventskalender - Tag: 21</h1><div class='alert'>Glückwunsch! Du hast 1 Coin(s) erhalten.</div>"

TASKS = """
<a href="#all">Alle <span class="badge finished-tasks-tab">3</span></a>
<form class="button_to" method="post" action="/tasks/claim_all_rewards"><button>Alle abholen</button></form>
<form class="button_to" method="post" action="/tasks/claim_reward?return_to_category=all&amp;task_progress_id=5">
  <button class="btn btn-success">Abholen</button></form>
"""
TASKS_NOTHING = """
<a href="#all">Alle</a>
<form class="button_to" method="post" action="/tasks/claim_all_rewards"><button>Alle abholen</button></form>
<form class="button_to" method="post" action="/tasks/claim_reward?task_progress_id=5"><button>Abholen</button></form>
"""


class ParseTest(unittest.TestCase):
    def test_daily_bonus_picks_the_day_with_the_collect_button(self):
        action, fields, label = daily_bonus_form(DAILY)
        self.assertEqual(action, "/daily_bonuses/collect?day=2")
        self.assertEqual(fields, [])  # csrf token is added by GameApi.post
        self.assertIn("8.000 Credits", label)

    def test_daily_bonus_already_taken(self):
        self.assertIsNone(daily_bonus_form(DAILY_TAKEN))

    def test_advent_door_is_the_green_one(self):
        self.assertEqual(advent_door(CALENDAR), "/event-calendar/21")
        self.assertIsNone(advent_door(CALENDAR.replace("btn-success", "btn-adventskalender")))

    def test_tasks_only_when_a_reward_is_waiting(self):
        self.assertEqual(claim_all_tasks_form(TASKS), ("/tasks/claim_all_rewards", []))
        self.assertIsNone(claim_all_tasks_form(TASKS_NOTHING))  # buttons exist, but nothing finished
        self.assertEqual(rewards.claimable_tasks(TASKS), 3)


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "rewards.json"
        pages = {"/daily_bonuses": DAILY, "/event-calendar": CALENDAR, "/event-calendar/21": DOOR, "/tasks/index": TASKS}
        self.api = mock.Mock()
        self.api.get_html.side_effect = lambda path: pages[path]
        self.api.post.return_value = (True, {})

    def tearDown(self):
        self.tmp.cleanup()

    @mock.patch.object(rewards.activity, "log")
    def test_collects_all_three(self, log):
        done = Rewards(self.api, self.state).collect(datetime.date(2026, 12, 21))
        self.assertEqual(len(done), 3)
        self.assertIn("1 Coin(s)", done[1])
        posted = [c.args[0] for c in self.api.post.call_args_list]
        self.assertEqual(posted, ["/daily_bonuses/collect?day=2", "/tasks/claim_all_rewards"])
        self.assertEqual(json.loads(self.state.read_text())["advent"], "2026-12-21")

    @mock.patch.object(rewards.activity, "log")
    def test_advent_door_opened_once_per_day(self, log):
        bot = Rewards(self.api, self.state)
        bot.collect(datetime.date(2026, 12, 21))
        bot.next_daily = 0
        bot.collect(datetime.date(2026, 12, 21))
        opened = [c.args[0] for c in self.api.get_html.call_args_list].count("/event-calendar/21")
        self.assertEqual(opened, 1)

    @mock.patch.object(rewards.activity, "log")
    def test_tasks_are_checked_more_often_than_the_daily_pages(self, log):
        bot = Rewards(self.api, self.state)
        bot.collect(datetime.date(2026, 12, 21))
        self.api.get_html.reset_mock()
        self.assertEqual(len(bot.collect(datetime.date(2026, 12, 21))), 1)
        self.assertEqual([c.args[0] for c in self.api.get_html.call_args_list], ["/tasks/index"])

    @mock.patch.object(rewards.activity, "log")
    def test_one_failing_step_does_not_stop_the_others(self, log):
        def page(path):
            if path == "/daily_bonuses":
                raise RuntimeError("timeout")
            return {"/event-calendar": CALENDAR, "/event-calendar/21": DOOR, "/tasks/index": TASKS}[path]
        self.api.get_html.side_effect = page
        done = Rewards(self.api, self.state).collect(datetime.date(2026, 12, 21))
        self.assertEqual(len(done), 2)


if __name__ == "__main__":
    unittest.main()
