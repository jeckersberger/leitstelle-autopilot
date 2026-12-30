"""
Courses other players of the alliance opened: free seats there are taken before a course of our own is started or a school
is built. Our own courses are opened to the alliance as well, for the shortest time the game offers.
"""
import math
import re
import time

from . import activity

COURSES_PAGE = "/schoolings"
SEAT_PRICE = 200  # credits per person and day others pay in our courses; the game offers 0 to 500 in steps of 100
_TABLE_RE = re.compile(r'<table[^>]*id="schooling_opened_table".*?</table>', re.S)
_OWN_TABLE_RE = re.compile(r'<table[^>]*id="schooling_own_table".*?</table>', re.S)
_ROW_RE = re.compile(r'<tr[^>]*data-education-key="([^"]+)"[^>]*>(.*?)</tr>', re.S)
_CELL_RE = re.compile(r"<td([^>]*)>(.*?)</td>", re.S)
_ID_RE = re.compile(r'href="/schoolings/(\d+)"')
_WAIT_RE = re.compile(r'<select[^>]*name="alliance\[duration\]".*?</select>', re.S)


def _number(text):
    digits = re.sub(r"\D", "", re.sub(r"<[^>]+>", " ", text))
    return int(digits) if digits else 0


def parse_open(page):
    """[{id, key, name, free, price (per person and day), days}] of the courses with free seats, cheapest first."""
    table = _TABLE_RE.search(page or "")
    courses = []
    for key, row in _ROW_RE.findall(table.group(0) if table else ""):
        cells, number = _CELL_RE.findall(row), _ID_RE.search(row)
        if len(cells) < 4 or not number:
            continue
        seconds = re.search(r'sortValue="(\d+)"', cells[3][0], re.I)
        courses.append({"id": number.group(1), "key": key, "name": re.sub(r"<[^>]+>", "", cells[0][1]).strip(),
                        "free": _number(cells[1][1]), "price": _number(cells[2][1]),
                        "days": max(1, math.ceil(int(seconds.group(1)) / 86400)) if seconds else 7})
    return sorted((c for c in courses if c["free"] > 0), key=lambda c: c["price"])


def load(api):
    """The open courses of the alliance; empty without one."""
    return parse_open(api.get_html(COURSES_PAGE))


def shortest_wait(school_page):
    """Seconds a new course stays open for the alliance: the shortest choice of the form, 0 if there is none."""
    select = _WAIT_RE.search(school_page or "")
    return min((int(v) for v in re.findall(r'value="(\d+)"', select.group(0)) if int(v)), default=0) if select else 0


def _joined(api, course_id):
    """True if the game now lists the course among those with our own people."""
    table = _OWN_TABLE_RE.search(api.get_html(COURSES_PAGE) or "")
    return bool(table) and f'"/schoolings/{course_id}"' in table.group(0)


def join(manager, demand, taken):
    """
    Seats in open courses for the people in `demand` ({(school type, key): [(building, missing)]}); returns what is left.
    manager: TrainingManager (open_courses, people, pending). taken: ids that already sit in a course of this run.
    """
    left = {}
    for (school_type, key), needs in demand.items():
        needs = list(needs)
        for course in [c for c in manager.open_courses if c["key"] == key]:
            chosen, origin = [], {}
            for bid, missing in needs:
                for pid in manager._pick_people(bid, key, min(missing, course["free"] - len(chosen)), taken | set(chosen)):
                    chosen.append(pid)
                    origin[bid] = origin.get(bid, 0) + 1
            cost = course["price"] * len(chosen) * course["days"]
            if not chosen or (cost and not manager._can_spend(cost)):
                continue
            path = f"/schoolings/{course['id']}/education"
            if f'action="{path}"' not in (manager.api.get_html(f"/schoolings/{course['id']}") or ""):
                continue  # full or started by now
            fields = [("utf8", "✓"), ("commit", "Ausbilden"), *(("personal_ids[]", pid) for pid in chosen)]
            if not manager._act("training", f"Verbandslehrgang {course['name']}: {len(chosen)} Personen angemeldet", path,
                                fields=fields, cost=cost, key=key, people=len(chosen)):
                continue
            course["free"] -= len(chosen)
            if not manager.dry_run:
                if not _joined(manager.api, course["id"]):
                    course["free"] = 0
                    activity.log("error", f"Verbandslehrgang {course['name']}: Das Spiel hat die Anmeldung nicht angenommen")
                    continue
                until = time.time() + course["days"] * 86400
                manager.pending += [{"building": bid, "key": key, "count": n, "until": until} for bid, n in origin.items()]
                for bid in origin:
                    for person in manager.people.get(bid, []):
                        person["disabled"] = person["disabled"] or person["id"] in chosen
            taken.update(chosen)
            needs = [(bid, n - origin.get(bid, 0)) for bid, n in needs if n > origin.get(bid, 0)]
        if needs:
            left[school_type, key] = needs
    manager.open_courses = [c for c in manager.open_courses if c["free"] > 0]
    return left
