"""
Sprechwünsche (status 5): transports patients to a hospital and prisoners to a cell,
so the vehicles become free again and the missions can finish (credits only come then).
A trailer left without its towing vehicle also shows status 5: the nearest free one is sent to fetch it.

Status-5 vehicles are taken from /api/vehicles - the radio list on the main page is filled
by JavaScript after load and was often still empty when the bot read it. The transports run
as parallel fetch() calls inside the logged-in page, without any page navigation.
"""
import time

from . import activity, problems
from .first_needs import remember_transports
from .fleet import STATUS_SPRECHWUNSCH

MAX_PER_CYCLE = 60   # transports per cycle (2 requests each, run in parallel)
PARALLEL = 8         # simultaneous requests in the page
RECENT_SECONDS = 180  # /api/vehicles still reports status 5 for a while after the transport
ERROR_SECONDS = 20  # after a refused transport the next try comes this soon
TOW_SECONDS = 3600  # time for the towing vehicle to arrive, so that no second one is sent after a trailer

MESSAGES = {"patient": "Patient ins Krankenhaus", "prisoner": "Gefangener in Zelle",
            "tow": "Zugfahrzeug holt liegengebliebenen Anhänger"}

# For each vehicle: load its page, take the first green 'Anfahren' button (best target first;
# '/-1' = release without transport is skipped) and request it.
_TRANSPORT_JS = """
var ids = arguments[0], parallel = arguments[1], done = arguments[arguments.length - 1];
var results = {}, next = 0;
function target(html, id, refused) {
    var doc = new DOMParser().parseFromString(html, 'text/html');
    var kinds = [['patient', '/vehicles/' + id + '/patient/'], ['prisoner', '/vehicles/' + id + '/gefangener/'],
                 ['tow', '/vehicles/' + id + '/alarm?']];
    for (var k = 0; k < kinds.length; k++) {
        var links = doc.querySelectorAll('a.btn-success');
        for (var i = 0; i < links.length; i++) {
            var href = links[i].getAttribute('href') || '';
            if (href.indexOf(kinds[k][1]) === 0 && !/\\/-1$/.test(href) && href !== refused) { return [kinds[k][0], href]; }
        }
    }
    return null;
}
function one(id, refused, status) {  // refused: a target the game did not accept, e.g. because the last bed is gone
    return fetch('/vehicles/' + id, {credentials: 'same-origin'})
        .then(function (r) { return r.text(); })
        .then(function (html) {
            var t = target(html, id, refused);
            if (!t && refused) { results[id] = 'error ' + status; return; }
            if (!t) {  // the release button tells what the car is waiting for
                results[id] = html.indexOf('/vehicles/' + id + '/patient/-1') >= 0 ? 'no hospital'
                    : html.indexOf('/vehicles/' + id + '/gefangener/-1') >= 0 ? 'no cell' : 'no target';
                return;
            }
            return fetch(t[1], {credentials: 'same-origin'}).then(function (r) {
                if (!r.ok && !refused && t[0] !== 'tow') { return one(id, t[1], r.status); }
                results[id] = r.ok ? t[0] : 'error ' + r.status;
            });
        })
        .catch(function () { results[id] = 'error'; });
}
function worker() {
    if (next >= ids.length) { return Promise.resolve(); }
    return one(ids[next++]).then(worker);
}
var workers = [];
for (var w = 0; w < Math.min(parallel, ids.length); w++) { workers.push(worker()); }
Promise.all(workers).then(function () { done(results); });
"""


def status5_ids(vehicles):
    return [v["id"] for v in vehicles if v.get("fms_real") == STATUS_SPRECHWUNSCH]


class Sprechwunsch:
    """Handles all waiting vehicles of a cycle; each one only once while the API lags behind."""
    def __init__(self, browser, api):
        self.browser = browser
        self.api = api
        self.recent = {}  # vehicle id -> time it was handled

    def sprechwunsch(self, vehicles=None):
        """
        :param vehicles: current /api/vehicles list if already loaded this cycle (saves a request)
        :return: {'patient': n, 'prisoner': n, 'tow': n, 'no hospital': n, 'no cell': n, 'no target': n, 'error <status>': n}
        """
        if vehicles is None:
            vehicles = self.api.vehicles()
        now = time.time()
        self.recent = {vid: ts for vid, ts in self.recent.items() if now - ts < RECENT_SECONDS}  # a tow lies in the future
        ids = [vid for vid in status5_ids(vehicles) if vid not in self.recent]
        if not ids:
            return {}
        print(f"Sprechwünsche: {len(ids)} waiting, handling up to {MAX_PER_CYCLE}")
        self.api._ensure_game_page()
        batch = ids[:MAX_PER_CYCLE]
        per_vehicle = self.browser.execute_async_script(_TRANSPORT_JS, batch, PARALLEL) or {}
        for vid in batch:
            self.recent[vid] = now

        results = {}
        for vehicle_id, kind in per_vehicle.items():
            results[kind] = results.get(kind, 0) + 1
            if kind == "tow":
                self.recent[int(vehicle_id)] = now + TOW_SECONDS - RECENT_SECONDS
            if kind.startswith("error"):
                self.recent[int(vehicle_id)] = now + ERROR_SECONDS - RECENT_SECONDS
                problems.note(f"Das Spiel nimmt einen Transport nicht an (HTTP {kind.partition(' ')[2] or 'keine Antwort'})", vehicle=vehicle_id)
            if kind in MESSAGES:
                activity.log("sprechwunsch", MESSAGES[kind], vehicle=vehicle_id)
        remember_transports(per_vehicle.values())
        print(f"   Sprechwünsche handled: {results}")
        return results
