import json

from pingala.tools import student


def test_timetable_is_saved(session):
    result = json.loads(student.timetable(semester="Even"))
    assert result["course_detail_pks"] == ["PK1"]
    with open(result["full_timetable_file"], encoding="utf-8") as fh:
        assert json.load(fh)["rows"] == [["1", "XX", "SAMPLE COURSE (XX101)"]]
    assert "available" in json.loads(student.timetable(session="1980"))


def test_grades(session):
    result = json.loads(student.grades())
    assert result["current_cpi"] == "8.0"
    assert result["courses"][0]["course_type"] == "DC"
    assert result["semesters"][0]["spi"] == "8.5"


def test_attendance_drops_html_values(session):
    assert json.loads(student.attendance())["records"] == [{"day": "Mon"}]
