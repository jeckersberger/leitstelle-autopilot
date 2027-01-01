"""
Collects free rewards: daily login bonus, advent calendar door, finished tasks/events.
Everything runs via fetch() inside the logged-in page (GameApi), no page navigation.
"""
import datetime
import html
import json
import re
import time

from . import activity, problems
from .paths import RUNTIME_DIR

REWARDS_FILE = RUNTIME_DIR / "rewards.json"
INTERVAL_SECONDS = 300  # tasks finish during play
DAILY_INTERVAL = 1800   # login bonus and calendar: once a day anyway

_FORM_RE = re.compile(r"<form\b([^>]*)>(.*?)</form>", re.S | re.I)
_ATTR_RE = re.compile(r'([\w:-]+)\s*=\s*"([^"]*)"')
_INPUT_RE = re.compile(r"<input\b([^>]*)>", re.I)
_LINK_RE = re.compile(r"<a\b([^>]*)>", re.I)
_TAG_RE = re.compile(r"<[^>]+>")


def _attrs(tag_inner):
    return {k.lower(): html.unescape(v) for k, v in _ATTR_RE.findall(tag_inner)}


def _forms(page):
    """[(action, hidden_fields, inner_html)] of all forms on the page."""
    result = []
    for head, body in _FORM_RE.findall(page or ""):
        action = _attrs(head).get("action", "")
        fields = []
        for inp in _INPUT_RE.findall(body):
            a = _attrs(inp)
            if a.get("type", "").lower() == "hidden" and a.get("name") and a.get("name") != "authenticity_token":
                fields.append((a["name"], a.get("value", "")))
        result.append((action, fields, body))
    return result


def daily_bonus_form(page):
    """The collect form of today's login bonus (the one with the active collect button), or None."""
    for action, fields, body in _forms(page):
        if "/daily_bonuses/collect" in action and "collect-button" in body:
            return action, fields, re.sub(r"\s+", " ", _TAG_RE.sub(" ", body)).strip()
    return None


def advent_door(page):
    """href of the door that can be opened now (green button), or None."""
    for tag in _LINK_RE.findall(page or ""):
        a = _attrs(tag)
        if re.fullmatch(r"/event-calendar/\d+", a.get("href", "")) and "btn-success" in a.get("class", "").split():
            return a["href"]
    return None


def claimable_tasks(page):
    """Finished tasks waiting for their reward: the counter badge on the 'Alle' tab
    (claim buttons exist for unfinished tasks too, so they can't be counted)."""
    match = re.search(r'class="[^"]*finished-tasks-tab[^"]*"[^>]*>\s*(\d+)', page or "")
    return int(match.group(1)) if match else 0


def claim_all_tasks_form(page):
    """The 'claim all' form if at least one reward is waiting, else None."""
    if not claimable_tasks(page):
        return None
    for action, fields, _ in _forms(page):
        if action.startswith("/tasks/claim_all_rewards"):
            return action, fields
    return None


def _reward_text(page):
    match = re.search(r"Du hast ([^<.!]+) erhalten", _TAG_RE.sub(" ", page or ""))
    return re.sub(r"\s+", " ", match.group(1)).strip() if match else None


class Rewards:
    """Collects login bonus, advent calendar door and finished tasks; remembers what is done for today."""
    def __init__(self, api, state_file=REWARDS_FILE):
        self.api = api
        self.state_file = state_file
        self.next_daily = 0

    def _state(self):
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, state):
        self.state_file.write_text(json.dumps(state), encoding="utf-8")

    def collect(self, today=None):
        """Collects everything available; returns a list of short descriptions."""
        today = (today or datetime.date.today()).isoformat()
        state, done = self._state(), []
        steps = [("tasks", self._tasks)]
        if time.time() >= self.next_daily:
            self.next_daily = time.time() + DAILY_INTERVAL
            steps = [("daily", self._daily), ("advent", self._advent)] + steps
        for name, step in steps:
            try:
                text = step(state, today)
            except Exception as e:
                problems.caught(f"Belohnungen abholen ({name})", e)
                continue
            problems.worked(f"Belohnungen abholen ({name})")
            if text:
                done.append(text)
                activity.log("reward", text)
        self._save(state)
        return done

    def _daily(self, state, today):
        """Daily login bonus."""
        form = daily_bonus_form(self.api.get_html("/daily_bonuses"))
        if not form:
            return None
        action, fields, label = form
        ok, _ = self.api.post(action, fields)
        return f"Täglicher Login-Bonus abgeholt: {label}" if ok else None

    def _advent(self, state, today):
        """Today's door of the advent calendar, once a day."""
        if state.get("advent") == today:  # the door stays green after opening
            return None
        door = advent_door(self.api.get_html("/event-calendar"))
        if not door:
            return None
        state["advent"] = today
        gift = _reward_text(self.api.get_html(door))  # opening the door page collects it
        return f"Adventskalender Tag {door.rsplit('/', 1)[-1]}: {gift or 'geöffnet'}"

    def _tasks(self, state, today):
        """All finished tasks and events with one request."""
        page = self.api.get_html("/tasks/index")
        form = claim_all_tasks_form(page)
        if not form:
            return None
        ok, _ = self.api.post(*form)
        return f"Belohnungen für Aufgaben und Events abgeholt ({claimable_tasks(page)} Stück)" if ok else None
