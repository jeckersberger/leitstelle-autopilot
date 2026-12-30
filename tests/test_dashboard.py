import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import http.client  # noqa: E402
import json  # noqa: E402
import tempfile  # noqa: E402

from missionchief import activity, control, dashboard  # noqa: E402
from missionchief.dashboard import summarize  # noqa: E402
from missionchief.mission_manager import waiting_missions  # noqa: E402

_tmp = tempfile.mkdtemp()
control.CONTROL_FILE = os.path.join(_tmp, "control.json")
activity.LOG_FILE = os.path.join(_tmp, "activity.jsonl")
activity.STATE_FILE = os.path.join(_tmp, "state.json")


class SummaryTest(unittest.TestCase):
    def test_counts_only_window_and_buckets_alarms_per_hour(self):
        now = 100_000
        entries = [  # newest first, like activity.read_recent
            {"ts": now - 10, "kind": "alarm", "data": {"sent": {"LF": 2, "RTW": 1}}},
            {"ts": now - 100, "kind": "sprechwunsch"},
            {"ts": now - 200, "kind": "station", "msg": "Neue Wache", "data": {"cost": 1000}},
            {"ts": now - 300, "kind": "hire", "msg": "Werbung"},
            {"ts": now - 3600 * 2 - 5, "kind": "alarm",
             "data": {"sent": {"NEF": 1, "Wasser (l)": 9000, "Polizisten": 6}}},  # litres/people are no vehicles
            {"ts": now - 3600 * 30, "kind": "alarm", "data": {"sent": {"LF": 9}}},  # outside 24 h
        ]
        result = summarize(entries, hours=24, now=now)
        self.assertEqual(result["counts"]["alarm"], 2)
        self.assertEqual(result["counts"]["sprechwunsch"], 1)
        self.assertEqual(result["vehicles_sent"], 4)
        self.assertEqual(result["alarms_per_hour"][23], 1)
        self.assertEqual(result["alarms_per_hour"][21], 1)
        self.assertEqual(result["spent"], 1000)
        self.assertEqual([(b["kind"], b["cost"]) for b in result["built"]], [("station", 1000), ("hire", 0)])


class SwitchDisplayTest(unittest.TestCase):
    def test_state_file_locked_for_a_moment(self):
        opened = unittest.mock.mock_open(read_data='{"credits": 5}')
        with unittest.mock.patch("builtins.open", side_effect=[PermissionError(), opened.return_value]):
            self.assertEqual(activity.read_state(), {"credits": 5})

    def test_switch_shows_at_once_but_never_revives_a_stopped_bot(self):
        state = {"status": "running", "dry_run": False, "upgrade_bot": True}
        shown = dashboard.with_switches(state, {"dry_run": True, "paused": True})
        self.assertEqual((shown["dry_run"], shown["status"]), (True, "paused"))
        self.assertEqual(state["dry_run"], False)
        self.assertEqual(dashboard.with_switches({"status": "stopped"}, {"paused": False})["status"], "stopped")


class WaitingTest(unittest.TestCase):
    def test_red_missions_longest_waiting_first(self):
        def mission(number, state, since, name="", unmet=None):
            return unittest.mock.Mock(id=str(number), starts_at=None, list_state=state, red_since=since, title="BRAND",
                                      list_name=name, unmet=unmet or {})

        result = waiting_missions([mission(1, "red", 50), mission(2, "green", None),
                                   mission(3, "red", 10, "Unfall, 12345 Musterstadt", {"FuStW (AP)": ([184], 1)})])
        self.assertEqual([(m["id"], m["name"], m["missing"]) for m in result],
                         [("3", "Unfall", {"FuStW (AP)": 1}), ("1", "BRAND", {})])


class ControlTest(unittest.TestCase):
    PORT = 8799

    @classmethod
    def setUpClass(cls):
        dashboard.start(cls.PORT, open_browser=False)

    def post(self, body, headers, path="/api/control"):
        conn = http.client.HTTPConnection("127.0.0.1", self.PORT, timeout=5)
        conn.request("POST", path, json.dumps(body), headers)
        response = conn.getresponse()
        return response.status, response.read()

    def own(self, **extra):
        return {"Host": f"127.0.0.1:{self.PORT}", "X-Bot-Control": "1", "Content-Type": "application/json", **extra}

    def test_dashboard_can_pause_and_switch_dry_run(self):
        status, _ = self.post({"paused": True, "dry_run": False}, self.own(Origin=f"http://127.0.0.1:{self.PORT}"))
        self.assertEqual(status, 200)
        self.assertEqual(control.read(), {"paused": True, "dry_run": False})

    def test_sharing_switch(self):
        self.assertEqual(self.post({"share_alliance": True}, self.own())[0], 200)
        self.assertTrue(control.read()["share_alliance"])
        self.assertTrue(dashboard.with_switches({"status": "running"}, control.read())["share_alliance"])
        self.assertIn("Im Verband teilen an", activity.read_recent(1)[0]["msg"])
        os.remove(control.CONTROL_FILE)

    def test_reserve(self):
        self.addCleanup(lambda: os.path.exists(control.CONTROL_FILE) and os.remove(control.CONTROL_FILE))
        self.assertEqual(self.post({"credit_reserve": 50000}, self.own())[0], 200)
        self.assertIn("Reserve 50.000 Credits", activity.read_recent(1)[0]["msg"])
        shown = dashboard.with_switches({"upgrade_bot": True, "credit_reserve": 1_000_000}, control.read())
        self.assertEqual(shown["credit_reserve"], 50000)
        self.assertNotIn("credit_reserve", dashboard.with_switches({}, control.read()))  # nothing is bought at all

    def test_share_of_profit(self):
        self.addCleanup(lambda: os.path.exists(control.CONTROL_FILE) and os.remove(control.CONTROL_FILE))
        self.assertEqual(dashboard.with_switches({"upgrade_bot": True}, {})["keep_profit"], 10)
        self.assertEqual(self.post({"keep_profit": 30}, self.own())[0], 200)
        self.assertIn("Gewinnanteil 30 %", activity.read_recent(1)[0]["msg"])
        self.assertEqual(dashboard.with_switches({"upgrade_bot": True}, control.read())["keep_profit"], 30)
        self.assertNotIn("keep_profit", dashboard.with_switches({}, control.read()))
        for share in (-1, 91, 12.5, "30", True):
            self.assertEqual(self.post({"keep_profit": share}, self.own())[0], 400)
        self.assertEqual(control.read()["keep_profit"], 30)

    def test_update_button(self):
        def update(body, **extra):
            return self.post(body, self.own(**extra), "/api/update")

        with unittest.mock.patch.object(dashboard.updater, "check", return_value={"count": 2}) as check:
            self.assertEqual(update({"action": "check"}, Origin="https://evil.example")[0], 403)
            check.assert_not_called()
            self.assertEqual(json.loads(update({"action": "check"})[1]), {"count": 2})
        with unittest.mock.patch.object(dashboard.updater, "install",
                                        side_effect=dashboard.updater.UpdateError("eigene Änderungen")):
            status, text = update({"action": "install", "target": "abc"})
        self.assertEqual((status, text.decode("utf-8")), (409, "eigene Änderungen"))
        self.assertEqual(update({"action": "install"})[0], 400)
        self.assertEqual(update({"action": "format"})[0], 400)

    def test_login_page(self):
        body = {"email": "a@example.org", "password": "geheim"}
        with unittest.mock.patch.object(dashboard.account, "submit") as submit:
            self.assertEqual(self.post(body, self.own(Origin="https://evil.example"), "/api/login")[0], 403)
            submit.assert_not_called()
            status, answer = self.post(body, self.own(), "/api/login")
            submit.assert_called_once_with("a@example.org", "geheim")
        self.assertEqual(status, 200)
        self.assertNotIn(b"geheim", answer)
        with unittest.mock.patch.object(dashboard.account, "submit", side_effect=ValueError("Der Bot läuft nicht.")):
            self.assertEqual(self.post(body, self.own(), "/api/login")[0], 400)

    def test_stop_button(self):
        self.addCleanup(control.stop_requested.clear)
        self.assertEqual(self.post({}, self.own(Origin="https://evil.example"), "/api/stop")[0], 403)
        self.assertFalse(control.stop_requested.is_set())
        with unittest.mock.patch.object(dashboard, "accounts") as accounts:
            accounts.slots.return_value = [1, 2]
            self.assertEqual(self.post({"reason": "update"}, self.own(), "/api/stop")[0], 200)
            accounts.ended.assert_not_called()
            self.assertEqual(self.post({}, self.own(), "/api/stop")[0], 200)
            accounts.ended.assert_called_once_with(1)
            self.assertEqual(self.post({"all": True}, self.own(), "/api/stop")[0], 200)
            accounts.request_stop.assert_called_once_with(2, "all")
            accounts.mark_removed.side_effect = ValueError("nicht der erste")
            control.stop_requested.clear()
            self.assertEqual(self.post({"remove": True}, self.own(), "/api/stop")[0], 400)
            self.assertFalse(control.stop_requested.is_set())
            self.assertEqual(self.post({}, self.own(), "/api/stop")[0], 200)
        self.assertTrue(control.stop_requested.is_set())

    def test_accounts(self):
        def ask(body, **extra):
            return self.post(body, self.own(**extra), "/api/accounts")

        with unittest.mock.patch.object(dashboard, "accounts") as accounts, \
                unittest.mock.patch.object(dashboard.launcher, "start_bot") as start:
            accounts.create.return_value, accounts.port.return_value = 2, 8766
            accounts.slots.return_value, accounts.active.return_value = [1, 2], False
            self.assertEqual(ask({"action": "add"}, Origin="https://evil.example")[0], 403)
            accounts.create.assert_not_called()
            self.assertEqual(json.loads(ask({"action": "add"})[1]), {"n": 2, "port": 8766})
            start.assert_called_once_with(2)
            for bad in ({"action": "start", "n": 7}, {"action": "start", "n": "2"}, {"action": "start", "n": True}, {"action": "x"}):
                self.assertEqual(ask(bad)[0], 400)
            accounts.active.return_value = True  # runs already
            self.assertEqual(ask({"action": "start", "n": 2})[0], 200)
            start.assert_called_once()

    def test_foreign_websites_and_bad_values_are_rejected(self):
        control.update({"paused": False})
        self.assertEqual(self.post({"paused": True}, self.own(Origin="https://evil.example"))[0], 403)
        self.assertEqual(self.post({"paused": True}, {"Host": f"127.0.0.1:{self.PORT}"})[0], 403)
        self.assertEqual(self.post({"paused": True}, self.own(Host="evil.example"))[0], 403)
        self.assertEqual(self.post({"paused": "yes"}, self.own())[0], 400)
        for reserve in (-1, 1.5, "5000", True, 10**12):
            self.assertEqual(self.post({"credit_reserve": reserve}, self.own())[0], 400)
        self.assertNotIn("credit_reserve", control.read())
        self.assertEqual(control.read().get("paused"), False)


if __name__ == "__main__":
    unittest.main()
