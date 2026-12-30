"""A small local imitation of the portal for the tests to run against."""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

# A config file that does not exist, so the tests do not read the real one.
os.environ["PINGALA_CONFIG"] = str(Path(__file__).with_name("no-such-config.json"))
for var in ("PINGALA_USER", "PINGALA_PASSWORD", "PINGALA_BASE_URL", "PINGALA_NO_CACHE_PASS"):
    os.environ.pop(var, None)

from pingala.client import portal as client
from pingala.config import CFG
from pingala.tools import session as session_tools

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
COURSE_ROWS = [
    ["1", "XX", "SAMPLE COURSE (XX101)", "", "OE-1 DC / REGULAR", "3-0-0-0(9)", "A TEACHER (I)", "",
     "MWF 09:00-10:00", "", "", "", "", "", ""],
    ["2", "XX", "OTHER COURSE (XX102)", "", "OE-1 DC / REGULAR", "3-0-0-0(9)", "B TEACHER (I)", "",
     "M (L01) T (L01)  09:30-10:30", "", "", "", "", "", ""],
]
TIMETABLE = (
    SELECTS
    + "<table><tr><th>No</th><th>Dept</th><th>Course</th></tr>"
    + "".join(f"<tr>{''.join(f'<td>{cell}</td>' for cell in row)}</tr>" for row in COURSE_ROWS)
    + """</table><a href="javascript:ViewCourseDetail('PK1')">view</a>"""
)
GRADES = """<strong>Current CPI:</strong><div>8.0</div><tbody><tr>""" + "".join(
    f"<td>{c}</td>"
    for c in ("1", "1999-2000", "1", "XX101", "Sample", '<input value="DC">', "A", "9", "", "", "")
) + "<tr><td>CPI/SPI -- 8.0/8.5</td>"
PAGES = {
    "severalForms": """<form></form><form><input name="search"></form>
<form method="post"><input name="title"><textarea name="details"></textarea></form>""",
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
        elif self.path.endswith("redirect"):
            self.send_response(307)
            self.send_header("Location", "http://localhost:9/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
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
    monkeypatch.setitem(CFG, "base_url", f"http://127.0.0.1:{httpd.server_port}")
    monkeypatch.setattr(session_tools, "ask_password", lambda user: "pa%ss")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    client.reset()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def session(portal):
    assert json.loads(session_tools.login("student"))["ok"]
    return portal
