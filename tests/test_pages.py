import json

import pytest

from pingala.tools import pages


@pytest.mark.parametrize("url", ["https://example.com/", "//example.com/x"])
def test_other_hosts_are_refused(session, url):
    for result in (
        pages.get_page(url),
        pages.raw_page(url),
        pages.submit_form("/IITK-0/editForm", {}, action_url="https://example.com/"),
    ):
        assert "refusing" in json.loads(result)["error"]
    assert session.submitted is None


def test_submit_form_keeps_current_values(session):
    result = json.loads(pages.submit_form("editForm", {"reason": "new text"}))
    assert result["ok"] and result["title"] == "Saved"
    path, data, token = session.submitted
    assert path == "/IITK-0/save" and token == "tok"
    assert data == {
        "_csrf": ["tok"], "pk": ["7"], "reason": ["new text"],
        "kind": ["b"], "slot": ["pm"], "agree": ["yes"],
    }


def test_submit_form_needs_a_matching_form(session):
    assert not json.loads(pages.submit_form("editForm", {}, form_action="nothing"))["ok"]
    assert session.submitted is None


def test_menu_and_missing_page(session):
    names = {p["name"] for p in json.loads(pages.menu())["pages"]}
    assert names == {"Check Timetable", "Edit Form"}
    assert json.loads(pages.navigate("missing"))["status_code"] == 404
