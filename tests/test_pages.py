import json

import pytest

from pingala.tools import pages


def _listed(value):
    return value if isinstance(value, list) else [value]


@pytest.mark.parametrize("url", ["https://example.com/", "//example.com/x"])
def test_other_hosts_are_refused(session, url):
    for result in (
        pages.get_page(url),
        pages.raw_page(url),
        pages.submit_form(
            "/IITK-0/editForm", {}, action_url="https://example.com/", dry_run=False
        ),
    ):
        assert "refusing" in json.loads(result)["error"]
    assert session.submitted is None


def test_submit_form_keeps_current_values(session):
    result = json.loads(pages.submit_form("editForm", {"reason": "new text"}, dry_run=False))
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


def test_preview_sends_nothing_and_reports_changes(session):
    result = json.loads(
        pages.submit_form("editForm", {"reason": "new text", "kind": "b", "reson": "typo"})
    )
    assert result["ok"] and result["dry_run"]
    assert session.submitted is None
    assert result["changes"] == {"reason": {"from": "old text", "to": "new text"}}
    assert result["unknown_fields"] == ["reson"]


def test_preview_matches_what_a_submission_sends(session):
    values = {"reason": "new text", "slot": "am"}
    preview = json.loads(pages.submit_form("editForm", values))
    assert json.loads(pages.submit_form("editForm", values, dry_run=False))["ok"]
    path, data, _ = session.submitted
    sent = {name: v for name, v in data.items() if name != "_csrf"}
    expected = {name: _listed(v) for name, v in preview["values"].items()}
    assert path == "/IITK-0/save" and sent == expected


def test_csrf_is_sent_but_not_returned(session):
    values = {"_csrf": "forged", "reason": "new text"}
    preview = json.loads(pages.submit_form("editForm", values))
    submitted = json.loads(pages.submit_form("editForm", values, dry_run=False))
    assert session.submitted[1]["_csrf"] == ["tok"]
    for result in (preview, submitted):
        assert '"_csrf"' not in json.dumps(result)
        assert '"tok"' not in json.dumps(result)
        assert '"forged"' not in json.dumps(result)


def test_preview_refuses_other_hosts(session):
    result = json.loads(
        pages.submit_form("/IITK-0/editForm", {}, action_url="https://example.com/")
    )
    assert "refusing" in result["error"]
    assert session.submitted is None


def test_menu_and_missing_page(session):
    names = {p["name"] for p in json.loads(pages.menu())["pages"]}
    assert names == {"Check Timetable", "Edit Form"}
    assert json.loads(pages.navigate("missing"))["status_code"] == 404


def test_redirects_to_other_hosts_are_refused(session):
    result = json.loads(pages.submit_form("editForm", {}, action_url="redirect", dry_run=False))
    assert "refusing to contact http://localhost:9/elsewhere" in result["error"]


def test_get_form_keeps_token_out_of_the_address(session):
    result = json.loads(pages.submit_form("editForm", {}, method="GET", action_url="listFormStatus",
                                          dry_run=False))
    assert result["ok"] and "pk=7" in result["url"] and "_csrf" not in result["url"]


def test_file_fields(session):
    assert json.loads(pages.submit_form("editForm", {}))["files_not_sent"] == ["doc"]
    result = json.loads(pages.submit_form("editForm", {"doc": "x.pdf"}, dry_run=False))
    assert "doc" in result["error"] and session.submitted is None


def test_form_is_chosen_by_its_fields(session):
    values = {"details": "text"}
    result = json.loads(pages.submit_form("severalForms", values))
    assert result["method"] == "POST" and result["unknown_fields"] == []
    assert result["values"] == {"title": "", "details": "text"}


def test_form_submitted_by_a_script_needs_an_address(session):
    values = {"search": "text"}
    for dry_run in (True, False):
        result = json.loads(pages.submit_form("severalForms", values, dry_run=dry_run))
        assert "action_url" in result["error"]
    result = json.loads(
        pages.submit_form("severalForms", values, method="POST", action_url="save", dry_run=False)
    )
    assert result["ok"] and session.submitted[0] == "/IITK-0/save"
