"""Runs the server against a small local imitation of the portal."""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

os.environ["PINGALA_CONFIG"] = os.devnull + ".missing"
for var in ("PINGALA_USER", "PINGALA_PASSWORD", "PINGALA_BASE_URL", "PINGALA_NO_CACHE_PASS"):
    os.environ.pop(var, None)

import server

LOGIN = """<title>Login</title><form action="/IITK-0/j_spring_security_check" method="post">
<input type="hidden" name="_csrf" value="login-token"><input name="username">
<input type="password" name="password"><input type="checkbox" name="remember"></form>"""
HOME = """<title>Home</title><meta name="_csrf" content="tok"><meta name="_csrf_header" content="X-CSRF-TOKEN">
<a href="javascript:loadForm('listViewTimetable')">Check Timetable</a>
<a href="javascript:loadForm('editForm')">Edit Form</a>
<a href="/IITK-0/j_spring_security_logout">Logout</a><table><tr><td>Dues</td><td>0</td></tr></table>"""
FORM = """<title>Edit</title><form action="/IITK-0/logout"></form>
<form action="/IITK-0/save" method="post"><input type="hidden" name="_csrf" value="tok">
<input type="hidden" name="pk" value="7"><textarea name="reason">old text</textarea>
<select name="kind"><option value="a">A</option><option value="b" selected>B</option></select>
<input type="radio" name="slot" value="am"><input type="radio" name="slot" value="pm" checked>
<input type="checkbox" name="agree" value="yes" checked><input type="checkbox" name="extra" value="1">
<input type="file" name="doc"><input type="submit" name="go"></form>"""
SELECTS = """<select id="academic_session_pk"><option value="">Pick</option><option value="S1">1999-2000</option></select>
<select id="semester_master_pk"><option value="O">Odd</option><option value="E">Even</option></select>"""
TIMETABLE = SELECTS + """<table><tr><th>No</th><th>Dept</th><th>Course</th></tr>
<tr><td>1</td><td>XX</td><td>SAMPLE COURSE (XX101)</td></tr></table>
<a href="javascript:ViewCourseDetail('PK1')">view</a>"""
GRADES = """<strong>Current CPI:</strong><div>8.0</div><tbody><tr>""" + "".join(
    f"<td>{c}</td>"
    for c in ("1", "1999-2000", "1", "XX101", "Sample", '<input value="DC">', "A", "9", "", "", "")
) + "<tr><td>CPI/SPI -- 8.0/8.5</td>"
PAGES = {
    "editForm": FORM,
    "listFormStatus": "<table><tr><td>Pre-registration</td></tr></table>",
    "viewGradesToStudent": GRADES,
}


class Portal(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, status=200, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        for header in headers:
            self.send_header(*header)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        url = urlsplit(self.path)
        page = url.path.removeprefix("/IITK-0/")
        if page == "login" or "sid=ok" not in self.headers.get("Cookie", ""):
            self.reply(LOGIN)
        elif page == "logincheck":
            self.reply(HOME)
        elif page == "listViewTimetable":
            self.reply(TIMETABLE if url.query else SELECTS)
        elif page == "listMyAttendanceDetails":
            self.reply(json.dumps({page: [{"day": "Mon", "link": "<a>"}]}))
        elif page in PAGES:
            self.reply(PAGES[page])
        else:
            self.reply("<title>Not found</title>", 404)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
        data = parse_qs(raw, keep_blank_values=True)
        if self.path.endswith("j_spring_security_check"):
            self.server.logins += 1
            if data["password"] == ["pa%ss"] and data["_csrf"] == ["login-token"]:
                self.reply(HOME, headers=[("Set-Cookie", "sid=ok; Path=/")])
            else:
                self.reply(LOGIN)
        elif self.path.endswith("j_spring_security_logout"):
            self.reply(LOGIN, headers=[("Set-Cookie", "sid=; Path=/")])
        else:
            self.server.submitted = (self.path, data, self.headers.get("X-CSRF-TOKEN"))
            self.reply("<title>Saved</title>")


@pytest.fixture
def portal(monkeypatch, tmp_path):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Portal)
    httpd.logins, httpd.submitted = 0, None
    threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setitem(server.CFG, "base_url", f"http://127.0.0.1:{httpd.server_port}")
    monkeypatch.setattr(server, "ask_secret", lambda prompt, title: "pa%ss")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    server._reset_state()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def session(portal):
    assert json.loads(server.login("student"))["ok"]
    return portal


def test_login_result_does_not_contain_password(portal):
    result = server.login("student")
    assert json.loads(result)["ok"]
    assert "pa%ss" not in result


def test_login_needs_a_username(portal):
    assert "no username" in json.loads(server.login())["error"]
    assert portal.logins == 0


def test_rejected_password_is_forgotten(portal, monkeypatch):
    monkeypatch.setattr(server, "ask_secret", lambda prompt, title: "wrong")
    assert "rejected" in json.loads(server.login("student"))["error"]
    assert server._state["password"] == ""


def test_tools_require_login(portal):
    assert json.loads(server.grades())["needs_login"]
    assert portal.logins == 0


def test_expired_session_is_renewed(session):
    server._state["session"].cookies.clear()
    assert json.loads(server.keepalive())["ok"]
    assert session.logins == 2


def test_logout_clears_session_and_password(session):
    result = json.loads(server.logout())
    assert result["logout_requested"] and not result["status_after"]["logged_in"]
    assert server._state["password"] == ""


@pytest.mark.parametrize("url", ["https://example.com/", "//example.com/x"])
def test_other_hosts_are_refused(session, url):
    for result in (
        server.get_page(url),
        server.raw_page(url),
        server.submit_form("/IITK-0/editForm", {}, action_url="https://example.com/"),
    ):
        assert "refusing" in json.loads(result)["error"]
    assert session.submitted is None


def test_submit_form_keeps_current_values(session):
    result = json.loads(server.submit_form("editForm", {"reason": "new text"}))
    assert result["ok"] and result["title"] == "Saved"
    path, data, token = session.submitted
    assert path == "/IITK-0/save" and token == "tok"
    assert data == {
        "_csrf": ["tok"], "pk": ["7"], "reason": ["new text"],
        "kind": ["b"], "slot": ["pm"], "agree": ["yes"],
    }


def test_submit_form_needs_a_matching_form(session):
    assert not json.loads(server.submit_form("editForm", {}, form_action="nothing"))["ok"]
    assert session.submitted is None


def test_timetable_is_saved(session):
    result = json.loads(server.timetable(semester="Even"))
    assert result["course_detail_pks"] == ["PK1"]
    with open(result["full_timetable_file"], encoding="utf-8") as fh:
        assert json.load(fh)["rows"] == [["1", "XX", "SAMPLE COURSE (XX101)"]]
    assert "available" in json.loads(server.timetable(session="1980"))


def test_grades(session):
    result = json.loads(server.grades())
    assert result["current_cpi"] == "8.0"
    assert result["courses"][0]["course_type"] == "DC"
    assert result["semesters"][0]["spi"] == "8.5"


def test_menu_attendance_and_missing_page(session):
    names = {p["name"] for p in json.loads(server.menu())["pages"]}
    assert names == {"Check Timetable", "Edit Form"}
    assert json.loads(server.attendance())["records"] == [{"day": "Mon"}]
    assert json.loads(server.navigate("missing"))["status_code"] == 404


def test_pinentry_password_is_decoded(tmp_path):
    fake = tmp_path / "pinentry"
    fake.write_text(
        "#!/bin/sh\necho OK ready\nwhile read cmd rest; do\n"
        'case $cmd in GETPIN) echo "D pa%25ss";; esac\necho OK\n'
        "[ $cmd = BYE ] && exit\ndone\n"
    )
    fake.chmod(0o755)
    assert server._ask_pinentry("Password:", "Login", str(fake)) == "pa%ss"
