"""Keeps the tests away from the data of a real bot."""
import pathlib
import tempfile

from missionchief import error_status

error_status.SOLVED_FILE = pathlib.Path(tempfile.mkdtemp()) / "solved.json"
