"""
Local live dashboard: serves dashboard/index.html plus the bot's activity log and state as JSON.
Listens on 127.0.0.1 only and exposes the runtime log data only. The login page
hands credentials in, they are never sent back.
"""
import json
import os
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import account, accounts, activity, area_map, control, error_report, launcher, updater
from .capacity import AMOUNT_LABELS
from .paths import ACCOUNT
from .balance import KEEP_PROFIT
from .placement import EXPAND_KM

HTML_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")
# further files of the page: address -> (file, type)
ASSETS = {"/favicon.ico": ("bot.ico", "image/x-icon"), "/map.js": ("map.js", "text/javascript; charset=utf-8"),
          "/errors.js": ("errors.js", "text/javascript; charset=utf-8"),
          "/reserve.js": ("reserve.js", "text/javascript; charset=utf-8"),
          "/accounts.js": ("accounts.js", "text/javascript; charset=utf-8")}
SUMMARY_KINDS = ("alarm", "sprechwunsch", "event_item", "training", "classroom", "school",
                 "hire", "purchase", "reward", "plan", "error", "share", "station", "extension", "recall")
BUILD_KINDS = ("station", "extension", "purchase", "school", "classroom", "training", "hire")
MAX_BUILT_SHOWN = 40
SWITCH_NAMES = {"paused": "Pause", "dry_run": "Probelauf", "share_alliance": "Im Verband teilen",
                "alliance_missions": "Verbandseinsätze"}


def summarize(entries, hours=24, now=None):
    """
    Counts per kind, alarms per hour and what was built/bought in the last `hours` hours (entries newest
    first). vehicles_sent leaves out needs measured in litres or people, so it is a lower bound.
    """
    now = now or time.time()
    start = now - hours * 3600
    counts = {k: 0 for k in SUMMARY_KINDS}
    vehicles_sent = spent = 0
    built = []
    per_hour = [0] * hours
    for entry in entries:
        ts = entry.get("ts", 0)
        if ts < start:
            break
        kind = entry.get("kind")
        if kind in counts:
            counts[kind] += 1
        if kind == "alarm":
            vehicles_sent += sum(amount for label, amount in entry.get("data", {}).get("sent", {}).items()
                                 if label not in AMOUNT_LABELS)
            per_hour[min(hours - 1, int((ts - start) // 3600))] += 1
        elif kind in BUILD_KINDS:
            cost = entry.get("data", {}).get("cost") or 0
            spent += cost
            if len(built) < MAX_BUILT_SHOWN:
                built.append({"ts": ts, "kind": kind, "msg": entry.get("msg", ""), "cost": cost})
    return {"hours": hours, "since": start, "counts": counts, "vehicles_sent": vehicles_sent,
            "alarms_per_hour": per_hour, "spent": spent, "built": built}


class Handler(BaseHTTPRequestHandler):
    """Serves the page and the read-only JSON API; the only write access is /api/control."""
    def log_message(self, *args):  # keep the bot console clean
        pass

    def _send(self, body, content_type, status=200):
        """Sends one complete response, never cached."""
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin")
        # the page opened as a local file / app preview may read the data; websites (http/https) may not
        if origin and not origin.startswith(("http://", "https://")):
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Content-Length", str(len(data)))
        try:
            self.end_headers()
            self.wfile.write(data)
        except ConnectionError:  # the window was closed meanwhile
            pass

    def _json(self, value):
        self._send(json.dumps(value, ensure_ascii=False), "application/json; charset=utf-8")

    def do_GET(self):
        """Page, live state, activity log, switches and the 24 h summary."""
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path in ("/", "/index.html"):
            try:
                with open(HTML_FILE, "rb") as file:
                    self._send(file.read(), "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send("dashboard/index.html fehlt", "text/plain; charset=utf-8", 500)
        elif url.path in ASSETS:
            name, content_type = ASSETS[url.path]
            with open(os.path.join(os.path.dirname(HTML_FILE), name), "rb") as file:
                self._send(file.read(), content_type)
        elif url.path == "/api/area":
            wanted = query.get("belt", [""])[0]
            belt = int(wanted) if wanted.isdigit() and int(wanted) in control.BELT_KM else control.read().get("belt_km", EXPAND_KM)
            self._json(area_map.view(belt))
        elif url.path == "/api/state":
            login = account.status()
            if self.headers.get("Origin"):  # not the dashboard itself: does not need to know the account
                login["account"] = None
            self._json({**with_switches(activity.read_state(), control.read()), "login": login,
                        "stopping": control.stop_requested.is_set()})
        elif url.path == "/api/activity":
            limit = max(1, min(1000, int(query.get("limit", ["200"])[0] or 200)))
            self._json(activity.read_recent(limit))
        elif url.path == "/api/errors":
            self._json(error_report.view(activity.read_recent(activity.MAX_LINES_KEPT)))
        elif url.path == "/api/control":
            self._json(control.read())
        elif url.path == "/api/accounts":
            if self.headers.get("Origin"):
                return self._send("forbidden", "text/plain", 403)
            self._json(account.overview())
        elif url.path == "/api/update":
            self._json(updater.status())
        elif url.path == "/api/summary":
            hours = max(1, min(72, int(query.get("hours", ["24"])[0] or 24)))
            entries = activity.read_recent(activity.MAX_LINES_KEPT)
            today = activity.read_state().get("today")
            if today and today["date"] != time.strftime("%d.%m.%Y"):  # from yesterday, the bot was off
                today = None
            self._json({**summarize(entries, hours), "today": today})
        else:
            self._send("not found", "text/plain", 404)

    def _is_own_page(self):
        """POSTs only from the dashboard itself: own host, own origin, custom header (forces CORS preflight)."""
        port = self.server.server_address[1]
        own = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return (self.headers.get("Host") in own and self.headers.get("X-Bot-Control") == "1"
                and (origin is None or origin.split("://", 1)[-1] in own))

    def do_POST(self):
        """Switches, update button, login and stopping the bot; only accepted from the dashboard page itself."""
        path = urlparse(self.path).path
        if path not in ("/api/control", "/api/update", "/api/login", "/api/stop", "/api/accounts"):
            return self._send("not found", "text/plain", 404)
        length = int(self.headers.get("Content-Length") or 0)
        # read first: Windows cuts the connection when an answer leaves unread data behind
        body = self.rfile.read(length) if 0 < length <= 2000 else b""
        if not self._is_own_page():
            return self._send("forbidden", "text/plain", 403)
        if not body:
            return self._send("bad request", "text/plain", 400)
        try:
            changes = json.loads(body)
            if not isinstance(changes, dict):
                raise ValueError("object expected")
            if path == "/api/update":
                return self._update(changes)
            if path == "/api/stop":
                return self._stop(changes)
            if path == "/api/accounts":
                return self._accounts(changes)
            if path == "/api/login":
                account.submit(changes.get("email"), changes.get("password"))
                return self._json(account.status())
            result = control.update(changes)
            if "belt_km" in changes:
                area_map.prepare(changes["belt_km"])
        except ValueError as error:
            return self._send(str(error), "text/plain; charset=utf-8", 400)
        activity.log("info", "Dashboard: " + ", ".join(_described(k, v) for k, v in changes.items()))
        self._json(result)

    def _stop(self, request):
        """
        {} ends this bot, {"all": true} the others too, {"remove": true} also deletes this account from the computer.
        {"reason": ...} comes from another bot that ends all of them.
        """
        if request.get("remove"):
            accounts.mark_removed(ACCOUNT)
        elif request.get("all"):
            for n in accounts.slots():
                accounts.started(n)
                if n != ACCOUNT and accounts.active(n):
                    accounts.request_stop(n, "all")
        elif "reason" not in request:
            accounts.ended(ACCOUNT)
        activity.log("info", "Bot wird für ein Update beendet" if request.get("reason") == "update" else "Dashboard: Bot wird beendet")
        control.stop_requested.set()
        self._json({"stopping": True})

    def _accounts(self, request):
        """{"action": "add"} sets up another account and starts its bot, {"action": "start", "n": 2} starts one again."""
        if request.get("action") == "add":
            n = accounts.create()
        elif request.get("action") == "start" and type(request.get("n")) is int and request["n"] in accounts.slots():
            n = request["n"]
        else:
            raise ValueError("unknown action")
        if not accounts.active(n):
            try:
                launcher.start_bot(n)
            except (OSError, launcher.StartError) as error:
                raise ValueError(str(error))
        self._json({"n": n, "port": accounts.port(n)})

    def _update(self, request):
        """{"action": "check"} asks GitHub, {"action": "install", "target": sha} installs that version."""
        if request.get("action") == "check":
            return self._json(updater.check())
        if request.get("action") != "install" or not isinstance(request.get("target"), str):
            raise ValueError("unknown action")
        try:
            self._json(updater.install(request["target"]))
        except updater.UpdateError as error:
            self._send(str(error), "text/plain; charset=utf-8", 409)


def _described(key, value):
    """A changed setting in words, for the log."""
    if key == "belt_km":
        return f"Randzone {value} km breit"
    if key == "credit_reserve":
        return f"Reserve {value:,} Credits".replace(",", ".")
    if key == "keep_profit":
        return f"Gewinnanteil {value} %"
    return f"{SWITCH_NAMES[key]} {'an' if value else 'aus'}"


def with_switches(state, switches):
    """
    The bot picks up a switch only at its next cycle. Showing the stored switch right away keeps the
    button from jumping back, which looked like a failed click and invited a second one.
    """
    state = dict(state)
    if "dry_run" in switches and state.get("upgrade_bot"):
        state["dry_run"] = switches["dry_run"]
    if "share_alliance" in switches:
        state["share_alliance"] = switches["share_alliance"]
    if "credit_reserve" in switches and state.get("upgrade_bot"):
        state["credit_reserve"] = switches["credit_reserve"]
    if state.get("upgrade_bot"):
        state["keep_profit"] = switches.get("keep_profit", KEEP_PROFIT)
    state["help_alliance"] = switches.get("alliance_missions", True)
    state["belt_km"] = switches.get("belt_km", EXPAND_KM)
    if "paused" in switches and state.get("status") in ("running", "paused"):
        state["status"] = "paused" if switches["paused"] else "running"
    return state


def start(port=8765, open_browser=True):
    """Starts the server in a daemon thread; returns the server (None if the port is taken)."""
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as error:
        print(f"Dashboard konnte nicht starten (Port {port}): {error}")
        return None
    threading.Thread(target=server.serve_forever, daemon=True, name="dashboard").start()
    url = f"http://127.0.0.1:{port}/"
    print(f"Dashboard: {url}")
    if open_browser:
        webbrowser.open(url)
    return server


if __name__ == "__main__":  # without the bot: python -m missionchief.dashboard [--no-open]
    import sys
    start(open_browser="--no-open" not in sys.argv)
    try:
        while not updater.restart_requested.wait(1):
            if control.stop_requested.is_set():
                raise SystemExit
        time.sleep(1)  # let the page receive its answer
        print("Update installiert - bitte neu starten.")
    except KeyboardInterrupt:
        pass
