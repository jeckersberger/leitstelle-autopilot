"""
Shares the player's own missions with the alliance ('Im Verband freigeben') while the dashboard switch is on.

The mission page offers the share button only for own missions that are not shared yet, so the page
is read first and exactly that link is requested. Runs as fetch() calls, without page navigation.
"""
from . import activity

MAX_PER_CYCLE = 10  # two requests each; a long list is worked off over a few cycles
PARALLEL = 4
MAX_TRIES = 3

_SHARE_JS = """
var ids = arguments[0], parallel = arguments[1], done = arguments[arguments.length - 1];
var results = {}, next = 0;
function one(id) {
    return fetch('/missions/' + id, {credentials: 'same-origin'})
        .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.text(); })
        .then(function (html) {
            var link = new DOMParser().parseFromString(html, 'text/html').getElementById('mission_alliance_share_btn');
            var href = link ? link.getAttribute('href') || '' : '';
            if (href.split('?')[0] !== '/missions/' + id + '/alliance') { results[id] = 'no button'; return; }
            return fetch(href, {credentials: 'same-origin'}).then(function (r) {
                results[id] = r.ok ? 'shared' : 'error';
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


class AllianceShare:
    """Remembers which missions were handled, so each one is shared only once."""
    def __init__(self, browser):
        self.browser = browser
        self.done = set()  # shared, or nothing to share
        self.tries = {}    # mission id -> failed attempts

    def run(self, mission_ids):
        """Shares up to MAX_PER_CYCLE missions that were not handled yet; returns the number shared."""
        current = set(mission_ids)
        self.done &= current  # forget finished missions
        self.tries = {mid: n for mid, n in self.tries.items() if mid in current}
        due = [mid for mid in mission_ids if mid not in self.done][:MAX_PER_CYCLE]
        if not due:
            return 0
        results = self.browser.execute_async_script(_SHARE_JS, due, PARALLEL) or {}
        shared = 0
        for mid in due:
            result = results.get(mid, "error")
            if result == "error":
                self.tries[mid] = self.tries.get(mid, 0) + 1
                if self.tries[mid] < MAX_TRIES:
                    continue
            shared += result == "shared"
            self.done.add(mid)
        if shared:
            print(f"Shared {shared} mission(s) with the alliance")
            activity.log("share", f"{shared} {'Einsatz' if shared == 1 else 'Einsätze'} im Verband geteilt", count=shared)
        return shared
