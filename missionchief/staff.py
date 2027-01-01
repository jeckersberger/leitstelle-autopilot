"""
Full staff list of a station (/buildings/<id>/personals).

The course selection of a school only lists people who are free. Trained people who sit in a
vehicle are missing there, so counting them on that page makes stations look undertrained.
"""
import html as html_lib
import json
import re

_ROW_RE = re.compile(r'<tr[^>]*data-filterable-by="([^"]*)"[^>]*>(.*?)</tr>', re.S | re.I)
_VEHICLE_RE = re.compile(r'Im Fahrzeug:\s*<a href="/vehicles/(\d+)"')


def parse_staff(page):
    """[{trainings: set, vehicle: id or None, free: bool}] for everybody employed at the station."""
    people = []
    for trainings, row in _ROW_RE.findall(page or ""):
        try:
            names = set(json.loads(html_lib.unescape(trainings) or "[]"))
        except ValueError:
            names = set()
        vehicle = _VEHICLE_RE.search(row)
        people.append({"trainings": names, "vehicle": int(vehicle.group(1)) if vehicle else None,
                       "free": "Verfügbar" in row})
    return people


def load_staff(api, building_id):
    return parse_staff(api.get_html(f"/buildings/{building_id}/personals"))


def in_class(api, building_id):
    """People of the station who attend a course. /api/buildings counts them as if they were there."""
    return len(re.findall(r"Im Unterricht:", api.get_html(f"/buildings/{building_id}/personals") or ""))


def usable_people(staff, course, vehicle_ids=()):
    """Trained people who are free or already sit in one of `vehicle_ids` (vehicles that need them)."""
    return [p for p in staff if course in p["trainings"] and (p["free"] or p["vehicle"] in vehicle_ids)]
