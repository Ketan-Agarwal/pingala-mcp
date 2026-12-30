import json

from pingala.client import portal as client
from pingala.tools import session as session_tools
from pingala.tools import student


def test_login_result_does_not_contain_password(portal):
    result = session_tools.login("student")
    assert json.loads(result)["ok"]
    assert "pa%ss" not in result


def test_login_needs_a_username(portal):
    assert "no username" in json.loads(session_tools.login())["error"]
    assert portal.logins == 0


def test_rejected_password_is_forgotten(portal, monkeypatch):
    monkeypatch.setattr(session_tools, "ask_password", lambda user: "wrong")
    assert "rejected" in json.loads(session_tools.login("student"))["error"]
    assert client.password == ""


def test_tools_require_login(portal):
    assert json.loads(student.grades())["needs_login"]
    assert portal.logins == 0


def test_expired_session_is_renewed(session):
    client.session.cookies.clear()
    assert json.loads(session_tools.keepalive())["ok"]
    assert session.logins == 2


def test_logout_clears_session_and_password(session):
    result = json.loads(session_tools.logout())
    assert result["logout_requested"] and not result["status_after"]["logged_in"]
    assert client.password == ""
