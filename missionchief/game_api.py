"""
Small helpers that talk to the game from inside the logged-in browser page via fetch(),
so no page navigation is needed (the mission logic keeps its current page).
"""
import json

from .utils import BASE_URL

_FETCH_JS = """
var url = arguments[0], method = arguments[1], body = arguments[2], done = arguments[arguments.length - 1];
var meta = document.querySelector('meta[name="csrf-token"]');
var headers = {'X-Requested-With': 'XMLHttpRequest'};
if (method === 'POST') {
    headers['Content-Type'] = 'application/x-www-form-urlencoded; charset=UTF-8';
    if (meta) { headers['X-CSRF-Token'] = meta.content; }
    if (meta && body.indexOf('authenticity_token=') < 0) {
        body = (body ? body + '&' : '') + 'authenticity_token=' + encodeURIComponent(meta.content);
    }
}
fetch(url, {method: method, credentials: 'same-origin', headers: headers, body: method === 'POST' ? body : undefined})
    .then(function (r) { return r.text().then(function (t) { done({status: r.status, url: r.url, text: t}); }); })
    .catch(function (e) { done({status: 0, url: url, text: String(e)}); });
"""


class GameApi:
    """The game's JSON and HTML endpoints, called with the login of the given browser."""
    def __init__(self, browser, timeout=30):
        self.browser = browser
        browser.set_script_timeout(timeout)

    def _ensure_game_page(self):
        # fetch() needs a page of the game (cookies + csrf meta tag)
        if not (self.browser.current_url or "").startswith(BASE_URL):
            self.browser.get(BASE_URL)

    def request(self, path, method="GET", fields=None):
        """fields: list of (name, value) tuples for POST bodies (repeated names allowed)."""
        self._ensure_game_page()
        from urllib.parse import urlencode
        body = urlencode(fields or [])
        url = path if path.startswith("http") else BASE_URL + path
        return self.browser.execute_async_script(_FETCH_JS, url, method, body)

    def get_json(self, path):
        """Parsed JSON answer; RuntimeError if the game sent something else (e.g. the login page)."""
        response = self.request(path)
        try:
            return json.loads(response["text"])
        except (TypeError, ValueError):
            raise RuntimeError(f"{path} did not return JSON (status {response.get('status')})")

    def get_html(self, path):
        return self.request(path)["text"]

    def post(self, path, fields=None):
        response = self.request(path, "POST", fields)
        ok = 200 <= response["status"] < 400
        return ok, response

    def credits(self):
        return int(self.get_json("/api/credits")["credits_user_current"])

    def buildings(self):
        return self.get_json("/api/buildings")

    def vehicles(self):
        return self.get_json("/api/vehicles")
