"""Tools for a student's own records."""

import datetime
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from ..app import portal_tool
from ..client import portal
from ..parsing import parse_grades, parse_page, select_options
from ..timetable import clashes, parse_course, pick, search


def _tables_and_text(link: str, params: dict[str, str] | None = None, limit: int = 1500) -> dict[str, Any]:
    page = portal.fragment(link, params)
    if not page["ok"]:
        return page
    return {"ok": True, "url": page["url"], "tables": page["tables"], "text": page["text"][:limit]}


def _current_semester() -> str:
    month = datetime.date.today().month
    if month >= 8:
        return "Odd"
    return "Even" if month <= 5 else "Summer"


def _load_timetable(session: str, semester: str) -> dict[str, Any]:
    """The timetable of one term, kept for 15 minutes because the page is
    large. An empty session is the newest and an empty semester the current
    one."""
    key = (session, semester or _current_semester())
    cached = portal.timetables.get(key)
    if cached and time.time() - cached["ts"] < 900:
        return cached

    html = portal.get_fragment("listViewTimetable").text
    sessions = select_options(html, "academic_session_pk")
    semesters = select_options(html, "semester_master_pk")

    def choose(options: list[tuple[str, str]], wanted: str) -> tuple[str, str] | None:
        return next((o for o in options if wanted.lower() in o[1].lower() or wanted == o[0]), None)

    ses, sem = choose(sessions, key[0]), choose(semesters, key[1])
    if not ses or not sem:
        raise ValueError(
            f"session/semester not found; sessions: {', '.join(t for _, t in sessions)}; "
            f"semesters: {', '.join(t for _, t in semesters)}"
        )
    r = portal.get_fragment(
        "listViewTimetable", {"academic_session_pk": ses[0], "semester_master_pk": sem[0]}
    )
    r.raise_for_status()
    rows = [
        [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
        for tr in BeautifulSoup(r.text, "html.parser").find_all("tr")
    ]
    portal.timetables[key] = {
        "session": ses[1],
        "semester": sem[1],
        "rows": [row for row in rows if len(row) == 15 and row[0].isdigit()],
        "page": parse_page(r.text, r.url),
        "pks": sorted(
            set(re.findall(r"(?:viewCourseContentDetail\?pk=|ViewCourseDetail\(')(\w+)", r.text))
        ),
        "ts": time.time(),
    }
    return portal.timetables[key]


def _courses(term: dict[str, Any]) -> list[dict[str, Any]]:
    return [parse_course(row) for row in term["rows"]]


def _untimed(courses: list[dict[str, Any]]) -> dict[str, list[str]]:
    return {c["code"]: c["untimed"] for c in courses if c["untimed"]}


@portal_tool
def timetable(session: str = "", semester: str = "") -> dict[str, Any]:
    """Get the course timetable. The reply holds the first 100 rows; the
    complete list is saved as JSON at full_timetable_file. To look for
    particular courses, use find_courses().

    Args:
        session: academic session, e.g. '2026-2027'. Newest by default.
        semester: 'Odd', 'Even' or 'Summer'. Current one by default.
    """
    term = _load_timetable(session, semester)
    saved_to = ""
    if term["rows"]:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pingala"
        cache.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9]+", "_", f"{term['session']}_{term['semester']}")
        out = cache / f"timetable_{name}.json"
        saved = {k: term[k] for k in ("session", "semester", "rows")}
        out.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        saved_to = str(out)

    return {
        "ok": True,
        "session": term["session"],
        "semester": term["semester"],
        "tables": term["page"]["tables"],
        "text": term["page"]["text"][:1500],
        "course_detail_pks": term["pks"][:40],
        "total_courses": len(term["rows"]),
        "full_timetable_file": saved_to,
    }


@portal_tool
def find_courses(
    query: str = "",
    department: str = "",
    within: str = "",
    fits_with: list[str] | None = None,
    session: str = "",
    semester: str = "",
    limit: int = 40,
) -> dict[str, Any]:
    """Search the timetable. A course must match every filter given.

    Args:
        query: words to find in the code, title, instructor or course type,
            e.g. 'OE-1' or 'machine learning'. Numbers match in full.
        department: department code, e.g. 'CSE'.
        within: free time that all of the course's meetings must fall in,
            e.g. 'TTh 14:00-18:00' or 'M 09:00-12:00, W 09:00-12:00'. Days
            are M, T, W, Th, F and S.
        fits_with: course codes the result must not clash with.
        session: academic session, e.g. '2026-2027'. Newest by default.
        semester: 'Odd', 'Even' or 'Summer'. Current one by default.
        limit: the most courses to return.

    Courses with no fixed time are left out when within or fits_with is
    used. A code in fits_with without its section stands for all sections.
    `untimed` names meetings the timetable gives no time for, in a course or
    in the fits_with courses: tell the user those could still clash. Labs may
    list the times of every batch, so a lab can rule out a course that fits
    the user's own batch.
    """
    term = _load_timetable(session, semester)
    courses = _courses(term)
    found = search(courses, query, department, within, fits_with)
    return {
        "ok": True,
        "session": term["session"],
        "semester": term["semester"],
        "matched": len(found),
        "untimed": _untimed(pick(courses, fits_with or [])),
        "courses": found[: max(1, limit)],
    }


@portal_tool
def check_clashes(courses: list[str], session: str = "", semester: str = "") -> dict[str, Any]:
    """Check whether courses overlap in the timetable, counting lectures,
    tutorials and practicals. Courses in different halves of the semester do
    not clash. `untimed` names meetings the timetable gives no time for: tell
    the user those could still clash. Labs and tutorials may list the times
    of every batch, so check the user's own batch before calling it a clash.

    Args:
        courses: course codes, e.g. ['CS330', 'MTH101/A']. A code without
            its section checks every section.
        session: academic session, e.g. '2026-2027'. Newest by default.
        semester: 'Odd', 'Even' or 'Summer'. Current one by default.
    """
    term = _load_timetable(session, semester)
    chosen = pick(_courses(term), courses)
    return {
        "ok": True,
        "session": term["session"],
        "semester": term["semester"],
        "clashes": clashes(chosen),
        "untimed": _untimed(chosen),
        "courses": chosen,
    }


@portal_tool
def course_detail(pk: str) -> dict[str, Any]:
    """Get a course's content page (handout information) by its pk from
    timetable()."""
    return portal.fragment("viewCourseContentDetail", {"pk": pk})


@portal_tool
def attendance(from_date: str = "", to_date: str = "") -> dict[str, Any]:
    """Get attendance records: status, in and out times, device and approval
    for each day. Dates are DD-MM-YYYY and default to the last 30 days."""
    today = datetime.date.today()
    to_date = to_date or today.strftime("%d-%m-%Y")
    from_date = from_date or (today - datetime.timedelta(days=30)).strftime("%d-%m-%Y")
    r = portal.get_fragment("listMyAttendanceDetails", {"from_date": from_date, "to_date": to_date})
    r.raise_for_status()
    records = [
        {
            k: v
            for k, v in item.items()
            if isinstance(v, (str, int, float)) and "<" not in str(v)
        }
        for item in r.json().get("listMyAttendanceDetails") or []
    ]
    return {
        "ok": True,
        "from_date": from_date,
        "to_date": to_date,
        "count": len(records),
        "records": records,
    }


@portal_tool
def form_status() -> dict[str, Any]:
    """Get the status of submitted academic forms (pre-registration,
    add/drop and so on) with courses, credits and dates."""
    return _tables_and_text("listFormStatus")


@portal_tool
def grades() -> dict[str, Any]:
    """Get the grade sheet: each completed course with session, semester
    (3 is summer), type, grade and credits, plus SPI and CPI per semester.
    Courses dropped mid-semester do not appear."""
    r = portal.get_fragment("viewGradesToStudent", {"_": str(int(time.time() * 1000))})
    result = parse_grades(r.text)
    result["ok"] = r.status_code == 200 and bool(result["courses"])
    if not result["ok"]:
        result["error"] = f"no grade rows found (HTTP {r.status_code})"
    return result


@portal_tool
def library_dues() -> dict[str, Any]:
    """Get unpaid library fines and past payments."""
    return _tables_and_text("listLibraryFineOutstanding")


@portal_tool
def complaints(status: str = "") -> dict[str, Any]:
    """List service complaints with id, category, date, assignee and status.
    Lodge a new one with submit_form('addLodgeComplaint', ..., method='POST',
    action_url='saveLodgeComplaintsStudent').

    Args:
        status: complaintStatus filter, e.g. 'OPEN'. The options are on the
            'listAllLodgeComplaint' page.
    """
    return _tables_and_text(
        "listAllLodgeComplaint", {"complaintStatus": status} if status else None
    )


@portal_tool
def complaint_detail(pk: str) -> dict[str, Any]:
    """Get one complaint by its pk from complaints()."""
    return portal.fragment("viewLodgeComplaints", {"pk": pk})


@portal_tool
def profile(detail: bool = False) -> dict[str, Any]:
    """Get the user's Pingala profile. detail=True returns the full student
    record (program, department, personal and academic details)."""
    return _tables_and_text(
        "viewStudentMasterDetails" if detail else "viewProfile", limit=4000 if detail else 2000
    )


@portal_tool
def leave_applications() -> dict[str, Any]:
    """List leave applications and the form for a new one."""
    return portal.fragment("listStudentLeaveApplyNew")


@portal_tool
def nominee_details() -> dict[str, Any]:
    """Get the nominee details from the Student Form A records."""
    return portal.fragment("myNomineeDetails")
