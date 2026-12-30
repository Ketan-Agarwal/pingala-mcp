import pytest

from pingala import timetable as tt


def row(
    title, lecture="", tutorial="", practical="", half="REGULAR", dept="XX", credits="3-0-0-0(9)"
):
    return ["1", dept, title, "( AB101  )", f"OE-1 DC,OE / {half}", credits, "A  TEACHER (I)",
            "", lecture, "", tutorial, "", practical, "", ""]


COURSES = [
    tt.parse_course(r)
    for r in (
        row("FIRST COURSE (XX101)", "MWF 09:00-10:00", tutorial="T 14:00-15:00"),
        row("SECOND COURSE (XX102)", "M (L01) W (L01)  09:30-10:30 ,Th (L02)  11:00-12:00"),
        row("EARLY MODULE (XX103M)", "TTh 11:00-12:00", half="FIRST-HALF"),
        row("LATE MODULE (XX104M)", "TTh 11:00-12:00", half="SECOND-HALF"),
        row("WITH SECTIONS (YY105) /A", "F 14:00-15:00", dept="YY"),
        row("WITH SECTIONS (YY105) /B", "F 09:00-10:00", dept="YY"),
        row("PROJECT (YY106)", dept="YY", credits="0-0-0-9(9)"),
    )
]


def codes(courses):
    return [c["code"] for c in courses]


def test_slots_with_and_without_rooms():
    assert tt.parse_slots("TTh 10:30-11:45 ,F 12:00-13:15") == [
        ("T", 630, 705), ("Th", 630, 705), ("F", 720, 795),
    ]
    rooms = "T (XX: H B Class room) Th (L01) Th (L02)  09:00-10:15"
    assert tt.parse_slots(rooms) == [("T", 540, 615), ("Th", 540, 615)]
    nested = "M (XX: AB2(518)) W ((AB-II)-434)  10:00-11:00"
    assert tt.parse_slots(nested) == [("M", 600, 660), ("W", 600, 660)]
    assert tt.parse_slots("") == []


def test_course_fields():
    course = COURSES[4]
    assert (course["code"], course["title"], course["half"]) == ("YY105/A", "WITH SECTIONS", "full")
    assert COURSES[2]["half"] == "first"


@pytest.mark.parametrize(
    "text",
    ["M, W, F 09:00-12:00", "M-F 09:00-18:00", "TuTh 14:00-18:00", "M/W 09:00-12:00",
     "M 02:00-05:00 PM", "M 05:00-02:00", "Tuesday afternoon"],
)
def test_partly_readable_times_are_refused(text):
    with pytest.raises(ValueError, match="cannot read"):
        tt.search(COURSES, within=text)


def test_single_digit_hours():
    assert tt.parse_slots("TTh 14:00-18:00, W 9:00-12:00")[-1] == ("W", 540, 720)


def test_meetings_without_a_time_are_listed():
    lab = tt.parse_course(row("LAB (XX107)", "M 09:00-10:00", credits="3-0-2-0(9)"))
    assert lab["untimed"] == ["practical"]
    odd = tt.parse_course(row("ODD (XX108)", "Mon 9 to 10"))
    assert odd["untimed"] == ["lecture"]
    assert COURSES[0]["untimed"] == COURSES[6]["untimed"] == []


def test_title_without_a_code():
    assert tt.parse_course(row("NO CODE HERE"))["title"] == "NO CODE HERE"


def test_numbers_match_in_full():
    baskets = [tt.parse_course(row(f"COURSE (ZZ{n})")) | {"type": t}
               for n, t in ((1, "OE-1 DC"), (2, "OE-10 DC"), (3, "OE-1-1 DC"))]
    assert codes(tt.search(baskets, "oe-1")) == ["ZZ1"]
    assert len(tt.search(baskets, "OE")) == 3
    assert codes(tt.search(COURSES, "YY105")) == ["YY105/A", "YY105/B"]


def test_clashes():
    found = tt.clashes(tt.pick(COURSES, ["xx101", "XX102", "XX103M", "XX104M"]))
    lectures = ["lecture", "lecture"]
    assert found == [
        {"courses": ["XX101", "XX102"], "times": [
            {"time": "M 09:30-10:00", "meetings": lectures},
            {"time": "W 09:30-10:00", "meetings": lectures},
        ]},
        {"courses": ["XX102", "XX103M"], "times": [{"time": "Th 11:00-12:00", "meetings": lectures}]},
        {"courses": ["XX102", "XX104M"], "times": [{"time": "Th 11:00-12:00", "meetings": lectures}]},
    ]


def test_pick_sections_and_unknown_codes():
    assert codes(tt.pick(COURSES, ["YY105"])) == ["YY105/A", "YY105/B"]
    assert codes(tt.pick(COURSES, ["yy105/b"])) == ["YY105/B"]
    with pytest.raises(ValueError, match="ZZ999"):
        tt.pick(COURSES, ["ZZ999"])


def test_search_filters():
    assert codes(tt.search(COURSES, "module teacher")) == ["XX103M", "XX104M"]
    assert codes(tt.search(COURSES, department="yy")) == ["YY105/A", "YY105/B", "YY106"]
    assert codes(tt.search(COURSES, within="TTh 11:00-13:00")) == ["XX103M", "XX104M"]
    assert codes(tt.search(COURSES, fits_with=["XX101"])) == ["XX103M", "XX104M", "YY105/A"]
