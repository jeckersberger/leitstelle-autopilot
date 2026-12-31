"""Which courses there are for whom, and how the game's pages about people and schools are read."""
import re

# building type -> (personnel category in vehicles.json, school building type)
CATEGORY_FOR_BUILDING = {
    0: ("Feuerwehr", 1), 18: ("Feuerwehr", 1),
    2: ("Rettungsdienst", 3), 20: ("Rettungsdienst", 3), 12: ("Rettungsdienst", 3), 21: ("Rettungsdienst", 3),
    6: ("Polizei", 8), 19: ("Polizei", 8), 11: ("Polizei", 8), 17: ("Polizei", 8),
    13: ("Polizei", 8),  # Polizeihubschrauberstation
    24: ("Polizei", 8), 29: ("Polizei", 8),  # Reiterstaffel, Autobahnpolizei
    5: ("Rettungsdienst", 3), 15: ("Rettungsdienst", 3), 25: ("Rettungsdienst", 3),  # RTH, water, mountain
    9: ("THW", 10),
}

_CHECKBOX_RE = re.compile(r"<input[^>]*schooling_checkbox[^>]*>")
_ATTR_RE = re.compile(r'([\w\[\]-]+)="([^"]*)"')
_OPTION_RE = re.compile(r'<option value="([a-z0-9_]+):(\d+)"[^>]*>([^<]*)</option>')
_ROOMS_RE = re.compile(r'name="building_rooms_use".*?</select>', re.S)
_DAYS_RE = re.compile(r"\((\d+) Tag")


def trainings_for(vehicle_type, category):
    """{training_key: people needed per vehicle} for a vehicle type in a personnel category."""
    staff = vehicle_type.get("staff", {})
    result = {}
    for key, spec in staff.get("training", {}).get(category, {}).items():
        if spec.get("all"):
            result[key] = staff.get("max", 1)
        else:
            result[key] = spec.get("min", 1)
    return result


def parse_personnel(html):
    """Snippet of /buildings/<id>/schooling_personal_select -> list of {id, disabled, trainings:set}."""
    people = []
    for tag in _CHECKBOX_RE.findall(html):
        attrs = dict(_ATTR_RE.findall(tag))
        trained = {k for k, v in attrs.items() if v == "true"}
        people.append({"id": attrs.get("value"), "disabled": " disabled" in tag or "disabled=" in tag,
                       "trainings": trained})
    return people


def parse_school(html):
    """School page -> (free rooms, {training_key: (option value, days)})."""
    courses = {}
    for key, num, text in _OPTION_RE.findall(html):
        days = _DAYS_RE.search(text)
        courses[key] = (f"{key}:{num}", int(days.group(1)) if days else 7)
    rooms_block = _ROOMS_RE.search(html)
    if rooms_block:
        free = len(re.findall(r"<option", rooms_block.group(0)))
    else:
        free = 1 if 'action="/buildings/' in html and "/education" in html and courses else 0
    return free, courses
