"""Turn timetable rows into courses, and compare their time slots."""

import re
from itertools import combinations
from typing import Any

DAYS = ("M", "T", "W", "Th", "F", "S")
HALVES = {"FIRST-HALF": "first", "SECOND-HALF": "second"}
MEETINGS = ("lecture", "tutorial", "practical")

# (day, start, end) with times in minutes from midnight
Slot = tuple[str, int, int]


def parse_slots(text: str) -> list[Slot]:
    """Read slots such as "MWF 09:00-10:00 ,Th 12:00-13:15". Rooms may follow
    each day, as in "M (L01) W (ESB2(518))  09:00-10:00". Raises ValueError
    if any part cannot be read, so that no day is dropped unnoticed."""
    slots = []

    def read(match: re.Match[str]) -> str:
        days, h1, m1, h2, m2 = match.groups()
        start, end = int(h1) * 60 + int(m1), int(h2) * 60 + int(m2)
        slots.extend((day, start, end) for day in re.findall(r"Th|[MTWFS]", days))
        return ""

    without_rooms = re.sub(r"\((?:[^()]|\([^()]*\))*\)", " ", text)
    unread = re.sub(
        r"((?:(?:Th|[MTWFS])\s*)+)\b(\d\d?):(\d\d)-(\d\d?):(\d\d)", read, without_rooms
    )
    if unread.strip(" ,") or any(start >= end for _, start, end in slots):
        raise ValueError(f"cannot read the times {text!r}; write them like 'TTh 14:00-18:00'")
    return list(dict.fromkeys(slots))


def parse_course(row: list[str]) -> dict[str, Any]:
    # The portal puts title, code and section in one cell: "TITLE (AB123) /C"
    m = re.fullmatch(r"(.*?)\s*\(([A-Z]+\d+[A-Z]?)\)\s*(?:/\s*(\w+))?\s*", row[2])
    title, code, section = m.groups() if m else (row[2], "", None)
    baskets, _, half = row[4].rpartition("/")
    course = {
        "code": f"{code}/{section}" if section else code,
        "title": title,
        "department": row[1],
        "instructor": " ".join(row[6].split()),
        "credits": row[5],
        "type": baskets.strip(),
        "prerequisites": " ".join(row[3].split()),
        "half": HALVES.get(half.strip(), "full"),
        **{name: " ".join(row[i].split()) for name, i in zip(MEETINGS, (8, 10, 12), strict=True)},
    }
    # Credits start with weekly lecture, tutorial and practical hours: "3-0-2-0(9)"
    timed = {meeting for meeting, _ in slots_of(course)}
    hours = dict(zip(MEETINGS, course["credits"].split("-"), strict=False))
    course["untimed"] = [
        name
        for name in MEETINGS
        if name not in timed and (course[name] or hours.get(name, "0").strip() != "0")
    ]
    return course


def slots_of(course: dict[str, Any]) -> list[tuple[str, Slot]]:
    """Each readable slot of a course with the meeting it belongs to."""
    slots = []
    for name in MEETINGS:
        try:
            slots += [(name, slot) for slot in parse_slots(course[name])]
        except ValueError:
            continue  # parse_course lists the meeting under "untimed"
    return slots


def overlaps(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    """The times at which two courses meet together, and which meeting of
    each course it is."""
    if {a["half"], b["half"]} == {"first", "second"}:
        return []
    found = {
        (DAYS.index(day), max(s1, s2), min(e1, e2), name1, name2)
        for name1, (day, s1, e1) in slots_of(a)
        for name2, (other, s2, e2) in slots_of(b)
        if day == other and s1 < e2 and s2 < e1
    }
    return [
        {
            "time": f"{DAYS[day]} {start // 60:02}:{start % 60:02}-{end // 60:02}:{end % 60:02}",
            "meetings": [name1, name2],
        }
        for day, start, end, name1, name2 in sorted(found)
    ]


def pick(courses: list[dict[str, Any]], codes: list[str]) -> list[dict[str, Any]]:
    """The courses with these codes. A code without its section picks every
    section. Raises ValueError for a code that is not in the timetable."""
    picked = []
    for code in codes:
        wanted = code.upper().replace(" ", "")
        matches = [c for c in courses if wanted in (c["code"], c["code"].split("/")[0])]
        if not matches:
            raise ValueError(f"{code} is not in this timetable")
        picked += [c for c in matches if c not in picked]
    return picked


def clashes(courses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Overlaps between different courses; sections of one course are not
    compared with each other."""
    return [
        {"courses": [a["code"], b["code"]], "times": times}
        for a, b in combinations(courses, 2)
        if a["code"].split("/")[0] != b["code"].split("/")[0] and (times := overlaps(a, b))
    ]


def search(
    courses: list[dict[str, Any]],
    query: str = "",
    department: str = "",
    within: str = "",
    fits_with: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Courses matching every filter that is given."""
    window = parse_slots(within)
    chosen = pick(courses, fits_with or [])
    # A number in the query must match in full: OE-1 is not OE-10 or OE-1-1
    words = [
        re.compile(re.escape(word) + r"(?!(?<=\d)-?\d)", re.IGNORECASE) for word in query.split()
    ]

    def matches(course: dict[str, Any]) -> bool:
        text = f"{course['code']} {course['title']} {course['instructor']} {course['type']}"
        if not all(word.search(text) for word in words):
            return False
        if department and course["department"] != department.upper():
            return False
        slots = slots_of(course)
        if (window or chosen) and not slots:
            return False
        if window and not all(
            any(day == d and s <= start and end <= e for d, s, e in window)
            for _, (day, start, end) in slots
        ):
            return False
        return not any(course in chosen or overlaps(course, other) for other in chosen)

    return [course for course in courses if matches(course)]
