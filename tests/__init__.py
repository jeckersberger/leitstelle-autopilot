"""Keeps the tests away from the data of a real bot."""
import pathlib
import tempfile

from missionchief import activity, error_status

_folder = pathlib.Path(tempfile.mkdtemp())
error_status.SOLVED_FILE = _folder / "solved.json"
activity.LOG_FILE, activity.BOT_LOG = str(_folder / "activity.jsonl"), _folder / "bot.log"
