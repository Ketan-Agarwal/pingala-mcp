import json

from conftest import COURSE_ROWS

from pingala.tools import student


def test_timetable_is_saved(session):
    result = json.loads(student.timetable(semester="Even"))
    assert result["course_detail_pks"] == ["PK1"]
    with open(result["full_timetable_file"], encoding="utf-8") as fh:
        assert json.load(fh)["rows"] == COURSE_ROWS
    assert "sessions: 1999-2000" in json.loads(student.timetable(session="1980"))["error"]


def test_grades(session):
    result = json.loads(student.grades())
    assert result["current_cpi"] == "8.0"
    assert result["courses"][0]["course_type"] == "DC"
    assert result["semesters"][0]["spi"] == "8.5"


def test_attendance_drops_html_values(session):
    assert json.loads(student.attendance())["records"] == [{"day": "Mon"}]


def test_find_courses_and_check_clashes(session):
    found = json.loads(student.find_courses("other", semester="Even"))
    assert [c["code"] for c in found["courses"]] == ["XX102"]
    result = json.loads(student.check_clashes(["XX101", "XX102"], semester="Even"))
    assert result["clashes"] == [{"courses": ["XX101", "XX102"], "times": [
        {"time": "M 09:30-10:00", "meetings": ["lecture", "lecture"]}
    ]}]
    assert "XX999" in json.loads(student.check_clashes(["XX999"], semester="Even"))["error"]
