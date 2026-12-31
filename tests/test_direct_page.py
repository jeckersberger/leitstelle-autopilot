"""Mission pages without a browser: reading, trailers, loading more and the alarm form."""
import unittest
from unittest import mock

import urllib3

from missionchief import control, direct_page, no_crew, utils, workers
from missionchief.alerts import alerts
from missionchief.alliance_missions import DRIVING, types_on_page
from missionchief.mission import Mission
from missionchief.mission_info import findInfo
from missionchief.utils import BASE_URL, NeedsChrome


def box(vehicle_id, type_id, km="1.5", **more):
    values = {"fms": 2, "trailer_vehicle_id": 0, "building_id": "7", "possible_tractive": "[]", **more}
    return (f'<tr><td><input type="checkbox"\n value="{vehicle_id}" class="vehicle_checkbox" name="vehicle_ids[]" data-distance="{km}" '
            + " ".join(f'{k}="{v}"' for k, v in values.items()) + f' vehicle_type_id="{type_id}" ></td></tr>')


def page(*boxes, missing="", patients="", more=False, extra=""):
    link = '<a href="/missions/5/missing_vehicles?sd=a&amp;sk=g" class="btn btn-warning missing_vehicles_load">Mehr</a>' if more else ""
    return f"""<html><head><script>var x = "<div id='missing_text'>nein</div>";</script></head><body>
    <h1 id="missionH1"> Kleiner <small>Brand</small></h1>
    <div id="missing_text" style=" ">{missing}</div>
    <div id="patient_full_view" style="display: none;">{patients}</div>
    <table id="mission_vehicle_driving"><tr><td><a href="/vehicles/1" vehicle_type_id="28">RTW</a></td></tr></table>{extra}
    <form id="mission_reply" action="/mission_replies" method="post"><input type="hidden" name="authenticity_token" value="falsch" /></form>
    <form id="mission-form" action="/missions/5/alarm" method="post"><input name="utf8" type="hidden" value="&#x2713;" />
    <input type="hidden" name="authenticity_token" value="a+b/c==" /><input type="submit" name="commit" value="Alarmieren" />
    <input type="hidden" name="next_mission" value="0" /><input type="text" name="suche" />{link}
    <tbody id="vehicle_show_table_body_all">{''.join(boxes)}</tbody>
    <input type="radio" value="2" checked="checked" name="vehicle_mode[9]" /><input type="radio" value="1" name="vehicle_mode[9]" />
    <a id="mission_alarm_btn" href="#">Alarmieren</a></form></body></html>"""


class FakeSession:
    """Answers with the given pages, one after the other, and notes what was sent."""
    def __init__(self, *sources):
        self.sources, self.posts, self.urls = list(sources), [], []

    def request(self, method, url, fields=None):
        self.urls.append(url)
        if method == "POST":
            self.posts.append((url, fields))
            return mock.Mock(status=302)
        return mock.Mock(status=200, data=self.sources.pop(0).encode())


def opened(*sources):
    result = direct_page.DirectPage(FakeSession(*sources))
    result.get(f"{BASE_URL}/missions/5")
    return result


class DirectPageTest(unittest.TestCase):
    def setUp(self):
        utils._claims.clear()
        no_crew.reset()

    def test_reads_what_the_mission_logic_asks_for(self):
        p = opened(page(box(1, 0), missing='<div data-requirement-type="vehicles"><b>Fehlende Fahrzeuge:</b> 2\xa0RTW, 1\xa0ELW\xa01</div>'
                                           '<div data-requirement-type="personnel"><b>Fehlendes Personal:</b> 3 Notärzte</div>',
                        patients='<div class="col mission_patient">Eva<div class="alert alert-danger">Wir benötigen: NEF, RTW</div></div>'))
        mission = Mission(p, f"{BASE_URL}/missions/5")
        self.assertEqual(mission._read_title(), "KLEINER BRAND")
        self.assertEqual(mission._read_missing(), ({"RTW": 2, "ELW\xa01": 1}, True))
        self.assertEqual(p.find_elements("id", "missing_text")[0].text,
                         "Fehlende Fahrzeuge: 2\xa0RTW, 1\xa0ELW\xa01\nFehlendes Personal: 3 Notärzte")
        self.assertEqual((alerts(p), mission._patient_count()), ({"NEF": 1, "RTW": 1}, 1))
        self.assertEqual(types_on_page(p, DRIVING), {28: 1})
        self.assertTrue(mission._exists("mission_vehicle_driving"))
        self.assertFalse(mission._exists("mission_vehicle_at_mission"))

    def test_hidden_text_does_not_count(self):
        p = opened(page().replace('id="missing_text" style=" ">', 'id="missing_text" style="display: none">1 RTW'))
        self.assertEqual(p.find_elements("id", "missing_text")[0].text, "")

    def test_alarm_sends_the_form_of_the_page(self):
        p = opened(page(box(11, 28, "9.0"), box(12, 28, "1.0"), box(13, 0)))
        self.assertEqual(utils.dispatch(p, {"RTW": ([28], 1), "LF": ([0], 1)}), {"RTW": 1, "LF": 1})
        self.assertEqual(p.session.posts, [(f"{BASE_URL}/missions/5/alarm", [
            ("utf8", "✓"), ("authenticity_token", "a+b/c=="), ("next_mission", "0"), ("vehicle_mode[9]", "2"),
            ("vehicle_ids[]", "11"), ("vehicle_ids[]", "13")])])

    def test_two_missions_never_get_the_same_vehicle(self):
        source = page(box(11, 28))
        first, second = opened(source), opened(source)
        self.assertEqual(utils.dispatch(first, {"RTW": ([28], 1)}), {"RTW": 1})
        self.assertEqual(utils.dispatch(second, {"RTW": ([28], 1)}), {"RTW": 0})
        self.assertEqual(second.session.posts, [])

    def test_loads_more_vehicles_when_needed(self):
        p = opened(page(box(11, 0), more=True), box(12, 28))
        self.assertEqual(utils.dispatch(p, {"RTW": ([28], 1)}), {"RTW": 1})
        self.assertEqual(p.session.urls[1], f"{BASE_URL}/missions/5/missing_vehicles?sd=a&sk=g")
        self.assertEqual(p.session.posts[0][1][-1], ("vehicle_ids[]", "12"))

    def test_a_trailer_needs_a_towing_vehicle_of_its_own(self):
        trailer = {"trailer": 1, "tractive_random": 1, "possible_tractive": "[41,39]", "tractive_building_random": 0}
        tows = box(21, 41), box(22, 41, building_id="8"), box(23, 41, fms=1)
        p = opened(page(box(31, 44, **trailer), box(32, 44, **trailer), *tows))
        self.assertEqual(utils.dispatch(p, {"DLE": ([44], 2)}), {"DLE": 1})  # the others stand elsewhere or are out
        self.assertEqual([v for k, v in p.session.posts[0][1] if k == "vehicle_ids[]"], ["31"])
        self.assertFalse(utils.is_claimed("32"))
        trailer["tractive_building_random"] = 1
        utils._claims.clear()
        self.assertEqual(utils.dispatch(opened(page(box(31, 44, **trailer), box(32, 44, **trailer), *tows)), {"DLE": ([44], 2)}), {"DLE": 2})
        fixed = {"trailer": 1, "tractive_random": 0, "tractive_vehicle_id": 23}
        self.assertEqual(utils.dispatch(opened(page(box(33, 44, **fixed), *tows)), {"DLE": ([44], 1)}), {"DLE": 0})

    def test_reads_the_help_page(self):
        row = "<tr>\n<td>{}</td>\n<td>\n {}\n</td></tr>"
        table = "<table><tr><th>Benötigte Fahrzeuge</th><th></th></tr>" + row.format("Benötigte Löschfahrzeuge", 2) + row.format("Benötigte ELW 1", 1) \
            + row.format("ELW 1 Anforderungswahrscheinlichkeit", 30) + "</table>"
        p = direct_page.DirectPage(FakeSession(page(extra='<a id="mission_help" href="/einsaetze/3?mission_id=5">Hilfe</a>'),
                                               f'<div class="col-md-4">Belohnung</div><div class="col-md-4">{table}</div>'))
        self.assertEqual(findInfo(p, f"{BASE_URL}/missions/5"), {"Löschfahrzeuge": 2})
        self.assertEqual(p.session.urls[1], f"{BASE_URL}/einsaetze/3?mission_id=5")

    def test_pages_that_need_the_games_script_go_to_chrome(self):
        for source in (page(missing="Gefangene sollen abtransportiert werden"), page(extra='<a id="easter-egg-link-3" href="#">Ei</a>')):
            with self.assertRaises(NeedsChrome):
                opened(source)
        p = opened(page())
        for ask in (lambda: p.find_elements("css selector", ".neu"), lambda: p.execute_script("return 1")):
            self.assertRaises(NeedsChrome, ask)

    def test_a_failed_alarm_frees_the_vehicles_for_the_second_try(self):
        p = opened(page(box(11, 28)))
        p.session.request = mock.Mock(side_effect=NeedsChrome("status 422"))
        with self.assertRaises(NeedsChrome):
            utils.dispatch(p, {"RTW": ([28], 1)})
        self.assertFalse(utils.is_claimed("11"))


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.session = direct_page.Session()
        self.session.http = mock.Mock()
        browser = mock.Mock(**{"execute_script.return_value": "UA", "get_cookies.return_value": [{"name": "a", "value": "1"}, {"name": "b", "value": "2"}]})
        self.session.take_over(browser)

    def test_uses_the_login_of_the_browser_and_only_for_the_game(self):
        self.session.http.request.return_value = mock.Mock(status=200, headers={})
        self.session.request("GET", f"{BASE_URL}/missions/5")
        sent = self.session.http.request.call_args.kwargs
        self.assertEqual((sent["headers"]["Cookie"], sent["redirect"]), ("a=1; b=2", False))
        for url in ("https://example.org/missions/5", BASE_URL + ".example.org/"):
            self.assertRaises(NeedsChrome, self.session.request, "GET", url)

    def test_errors_and_a_lost_login_go_to_chrome(self):
        for answer in (mock.Mock(status=500, headers={}), mock.Mock(status=302, headers={"Location": f"{BASE_URL}/users/sign_in"})):
            self.session.http.request.return_value = answer
            self.assertRaises(NeedsChrome, self.session.request, "GET", f"{BASE_URL}/missions/5")
        self.session.http.request.side_effect = urllib3.exceptions.ProtocolError("weg")
        self.assertRaises(NeedsChrome, self.session.request, "GET", f"{BASE_URL}/missions/5")


class PoolTest(unittest.TestCase):
    def setUp(self):
        self.browser = mock.Mock(**{"get_cookies.return_value": []})
        self.pool = workers.WorkerPool(self.browser, 3)
        self.addCleanup(self.pool.close)

    def test_every_mission_once_and_in_chrome_only_where_needed(self):
        missions = [mock.Mock(id=n) for n in range(20)]
        for m in missions:
            m.process.return_value = "sent"
        missions[4].process.side_effect = [NeedsChrome("Gefangene"), "waiting"]
        result = self.pool.process(missions)
        self.assertEqual(result, [(m, "waiting" if m.id == 4 else "sent") for m in missions])
        self.assertIs(missions[4].browser, self.browser)
        self.assertEqual([m.process.call_count for m in missions], [1] * 4 + [2] + [1] * 15)
        self.assertTrue(all(isinstance(m.browser, direct_page.DirectPage) for m in missions if m.id != 4))

    def test_the_real_mission_hands_over_to_chrome(self):
        mission = Mission(None, f"{BASE_URL}/missions/5")
        mission._process = mock.Mock(side_effect=[NeedsChrome("x"), "done"])
        self.assertEqual(self.pool.process([mission]), [(mission, "done")])

    def test_stops_when_the_player_ends_the_bot(self):
        with mock.patch.object(control.stop_requested, "is_set", return_value=True):
            self.assertEqual(self.pool.process([mock.Mock()]), [])
