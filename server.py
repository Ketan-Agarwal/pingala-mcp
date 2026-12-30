#!/usr/bin/env python3
"""MCP server for Pingala (https://pingala.iitk.ac.in), the IIT Kanpur
campus portal. See README.md for setup and the list of tools.

The password is read through a desktop or terminal prompt at login. It is
kept in memory for re-login unless cache_password is off, and is never
written to disk or included in the output of login().
"""

# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.2.0", "requests>=2.31.0", "beautifulsoup4>=4.12.0"]
# ///

from __future__ import annotations

import datetime
import functools
import html as html_lib
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import termios
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup, Tag

try:  # MCP SDK v1
    from mcp.server.fastmcp import FastMCP as _MCPServer
except ModuleNotFoundError:  # MCP SDK v2 (FastMCP renamed to MCPServer)
    from mcp.server.mcpserver import MCPServer as _MCPServer

mcp = _MCPServer("pingala")

# ---------------------------------------------------------------------------
# Config and session state
# ---------------------------------------------------------------------------

DEFAULTS: dict[str, Any] = {
    "username": "",
    "base_url": "https://pingala.iitk.ac.in",
    "login_path": "/IITK-0/login",
    "login_check_path": "/IITK-0/logincheck",
    "login_post_path": "/IITK-0/j_spring_security_check",
    "logout_path": "/IITK-0/j_spring_security_logout",
    "timeout_seconds": 15,
    "verify_tls": True,
    "cache_password": True,
}

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 PingalaMCP/1.0"
)
AJAX = {"X-Requested-With": "XMLHttpRequest"}


def _load_config() -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    path = Path(
        os.environ.get("PINGALA_CONFIG")
        or Path.home() / ".config" / "pingala" / "config.json"
    )
    if path.exists():
        user_cfg = json.loads(path.read_text(encoding="utf-8"))
        cfg.update({k: v for k, v in user_cfg.items() if k in DEFAULTS and v is not None})
    if os.environ.get("PINGALA_USER"):
        cfg["username"] = os.environ["PINGALA_USER"]
    if os.environ.get("PINGALA_BASE_URL"):
        cfg["base_url"] = os.environ["PINGALA_BASE_URL"]
    if os.environ.get("PINGALA_TIMEOUT"):
        cfg["timeout_seconds"] = int(os.environ["PINGALA_TIMEOUT"])
    if os.environ.get("PINGALA_NO_CACHE_PASS", "").lower() in ("1", "true", "yes"):
        cfg["cache_password"] = False
    cfg["base_url"] = cfg["base_url"].rstrip("/")
    return cfg


CFG = _load_config()
_state: dict[str, Any] = {}


def _reset_state() -> None:
    session = requests.Session()
    session.headers["User-Agent"] = UA
    _state.clear()
    _state.update(session=session, username="", password="", csrf=None, menu=None)


_reset_state()


def _site_url(path_or_url: str) -> str:
    """Resolve a path against the site root. URLs on any other host are
    refused, so a page or prompt cannot make the server send form data or
    CSRF tokens elsewhere."""
    url = urljoin(CFG["base_url"] + "/", path_or_url)
    if urlsplit(url)[:2] != urlsplit(CFG["base_url"])[:2]:
        raise ValueError(f"refusing to contact {url}: only {CFG['base_url']} is allowed")
    return url


def _portal_url(link: str) -> str:
    """Resolve a menu link ID against the portal root (/IITK-0/)."""
    return _site_url(CFG["login_path"].rsplit("/", 1)[0] + "/" + link.lstrip("/"))


def _request(method: str, url: str, **kwargs: Any) -> requests.Response:
    return _state["session"].request(
        method, url, timeout=CFG["timeout_seconds"], verify=CFG["verify_tls"], **kwargs
    )


# ---------------------------------------------------------------------------
# Password prompt
# ---------------------------------------------------------------------------


def _ask_pinentry(prompt: str, title: str, binary: str) -> str | None:
    try:
        proc = subprocess.Popen(
            [binary],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
    except OSError:
        return None

    def read_reply() -> list[str]:
        lines: list[str] = []
        while True:
            line = proc.stdout.readline()
            if not line:
                return lines
            line = line.rstrip("\n")
            lines.append(line)
            if line.startswith(("OK", "ERR")):
                return lines

    def send(cmd: str) -> list[str]:
        proc.stdin.write(cmd + "\n")
        proc.stdin.flush()
        return read_reply()

    greeting = read_reply()
    if not greeting or not greeting[0].startswith("OK"):
        proc.kill()
        return None

    out: str | None = None
    cancelled = False
    try:
        send(f"SETDESC {quote(title, safe=' ()')}")
        send(f"SETPROMPT {prompt}")
        for line in send("GETPIN"):
            if line.startswith("D "):
                out = unquote(line[2:])  # Assuan percent-escapes data
            elif line.startswith("ERR"):
                cancelled = True
    finally:
        try:
            proc.stdin.write("BYE\n")
            proc.stdin.flush()
        except OSError:
            pass
        proc.wait(timeout=5)
    if cancelled:
        raise RuntimeError("Password prompt cancelled by user.")
    return out


def _ask_zenity(prompt: str, title: str, binary: str) -> str | None:
    cmd = {
        "zenity": ["zenity", "--password", f"--title={title}", f"--text={prompt}"],
        "yad": ["yad", "--entry", "--hide-text", f"--title={title}", f"--text={prompt}"],
        "kdialog": ["kdialog", "--password", prompt],
    }[binary]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode == 0 and r.stdout:
        return r.stdout.rstrip("\n")
    if r.returncode != 0:
        raise RuntimeError("Password prompt cancelled by user.")
    return None


def _ask_systemd(prompt: str) -> str | None:
    binary = shutil.which("systemd-ask-password")
    if not binary:
        return None
    try:
        r = subprocess.run([binary, prompt], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode == 0 and r.stdout:
        return r.stdout.rstrip("\n")
    return None


def _ask_tty(prompt: str) -> str | None:
    try:
        with open("/dev/tty", "w+", encoding="utf-8") as tty:
            tty.write(prompt)
            tty.flush()
            fd = tty.fileno()
            old = termios.tcgetattr(fd)
            try:
                new = termios.tcgetattr(fd)
                new[3] &= ~termios.ECHO
                termios.tcsetattr(fd, termios.TCSANOW, new)
                line = tty.readline().rstrip("\n")
                tty.write("\n")
            finally:
                termios.tcsetattr(fd, termios.TCSANOW, old)
            return line or None
    except OSError:
        return None


def ask_secret(prompt: str, title: str) -> str:
    """Ask the user for a secret. GUI prompts come first because a terminal
    prompt would compete with an MCP client running in the same terminal.
    Raises RuntimeError if cancelled or if no prompt is available."""
    candidates: list[Callable[[], str | None]] = []

    def add(ask: Callable[[str, str, str], str | None], *binaries: str) -> None:
        for binary in binaries:
            if shutil.which(binary):
                candidates.append(functools.partial(ask, prompt, title, binary))

    if sys.platform == "darwin":
        add(_ask_pinentry, "pinentry-mac")
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        add(_ask_pinentry, "pinentry-gnome3", "pinentry-qt", "pinentry-gtk-2")
        add(_ask_zenity, "zenity", "yad", "kdialog")
    add(_ask_pinentry, "pinentry-tty", "pinentry-curses", "pinentry")
    candidates.append(lambda: _ask_systemd(prompt))
    candidates.append(lambda: _ask_tty(prompt))

    for candidate in candidates:
        try:
            secret = candidate()
        except (OSError, subprocess.TimeoutExpired):
            continue
        if secret:
            return secret
    raise RuntimeError(
        "No password prompt is available. Install pinentry, or set "
        "PINGALA_PASSWORD in the MCP server's environment."
    )


# ---------------------------------------------------------------------------
# HTML parsing
# ---------------------------------------------------------------------------


def _logged_in(html: str) -> bool:
    return "j_spring_security_check" not in html


def _title(soup: BeautifulSoup) -> str:
    return soup.title.get_text(strip=True) if soup.title else ""


def _option_value(option: Tag) -> str:
    return option.get("value", option.get_text(strip=True))


def _parse_fields(form: Tag) -> dict[str, dict[str, Any]]:
    """Form fields with the values a browser would submit by default."""
    fields: dict[str, dict[str, Any]] = {}
    for el in form.find_all(["input", "textarea", "select"])[:400]:
        name = el.get("name")
        kind = (el.get("type") or el.name).lower() if el.name == "input" else el.name
        if not name or kind in ("submit", "button", "reset"):
            continue
        if kind in ("radio", "checkbox"):
            field = fields.setdefault(name, {"type": kind, "value": [], "options": []})
            value = el.get("value", "on")
            field["options"].append(value)
            if el.has_attr("checked"):
                field["value"].append(value)
        elif kind == "select":
            options = el.find_all("option")
            chosen = [o for o in options if o.has_attr("selected")]
            if el.has_attr("multiple"):
                value = [_option_value(o) for o in chosen]
            else:
                value = _option_value((chosen or options)[0]) if options else ""
            fields[name] = {
                "type": kind,
                "value": value,
                "options": [_option_value(o) for o in options[:60]],
            }
        else:
            value = el.get_text() if kind == "textarea" else el.get("value", "")
            fields[name] = {"type": kind, "value": value}
    return fields


def _parse_page(html: str, page_url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    title = _title(soup)
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    links: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        links.setdefault(urljoin(page_url, a["href"]), " ".join(a.get_text().split())[:80])

    tables = []
    for table in soup.find_all("table")[:10]:
        rows = [
            [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            for tr in table.find_all("tr")[:100]
        ]
        rows = [r for r in rows if any(r)]
        if rows:
            tables.append({"rows": rows})

    return {
        "url": page_url,
        "title": title,
        "text": " ".join(soup.get_text().split())[:20000],
        "tables": tables,
        "forms": [
            {
                "method": (form.get("method") or "GET").upper(),
                "action": urljoin(page_url, form.get("action") or page_url),
                "fields": _parse_fields(form),
            }
            for form in soup.find_all("form")[:10]
        ],
        "links": [{"href": h, "text": t} for h, t in list(links.items())[:60]],
        "logged_in": _logged_in(html),
    }


def _select_options(html: str, name: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    select = soup.find("select", id=name) or soup.find("select", attrs={"name": name})
    if select is None:
        return []
    return [
        (o["value"].strip(), " ".join(o.get_text().split()))
        for o in select.find_all("option")
        if o.get("value", "").strip()
    ]


def _parse_grades(page: str) -> dict[str, Any]:
    """Parse viewGradesToStudent. Its <tr>s are never closed and the course
    type sits in a readonly <input>, so BeautifulSoup's table parse nests
    rows; split on <tr> and read cells directly instead."""
    def clean(s: str) -> str:
        s = re.sub(r"<[^>]+>", " ", s)
        return re.sub(r"\s+", " ", html_lib.unescape(s)).strip()

    def label(name: str) -> str:
        m = re.search(rf"<strong>{name}:</strong>.*?<div[^>]*>(.*?)</div>", page, re.S)
        return clean(m.group(1)) if m else ""

    courses: list[dict[str, str]] = []
    semesters: list[dict[str, str]] = []
    body = page[page.find("<tbody"):]
    for chunk in re.split(r"<tr\b[^>]*>", body)[1:]:
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", chunk, re.S)
        cpi = re.search(r"CPI/SPI\s*--\s*([\d.]+)\s*/\s*([\d.]+)", clean(chunk))
        if len(cells) >= 11 and clean(cells[0]).isdigit():
            ctype = re.search(r'value="([^"]*)"', cells[5])
            courses.append({
                "session": clean(cells[1]),
                "semester": clean(cells[2]),
                "course_id": clean(cells[3]),
                "course_name": clean(cells[4]),
                "course_type": ctype.group(1) if ctype else clean(cells[5]),
                "grade": clean(cells[6]),
                "credits": clean(cells[7]),
                "repeat_substitute": clean(cells[8]),
                "repeat_substitute_course": clean(cells[9]),
                "remarks": clean(cells[10]),
            })
        if cpi and courses:
            semesters.append({
                "session": courses[-1]["session"],
                "semester": courses[-1]["semester"],
                "cpi": cpi.group(1),
                "spi": cpi.group(2),
            })
    return {
        "current_cpi": label("Current CPI"),
        "current_course_credits": label("Current Course Credits"),
        "semesters": semesters,
        "courses": courses,
    }


# ---------------------------------------------------------------------------
# Login and portal requests
# ---------------------------------------------------------------------------


def _check_login() -> dict[str, Any]:
    try:
        r = _request("GET", _site_url(CFG["login_check_path"]))
        r.raise_for_status()
    except requests.RequestException as exc:
        return {"reachable": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "reachable": True,
        "logged_in": _logged_in(r.text),
        "final_url": r.url,
        "page_title": _title(BeautifulSoup(r.text, "html.parser")),
    }


def _login_fields(html: str) -> dict[str, str] | None:
    """Text and hidden fields (including _csrf) of the login form."""
    for form in BeautifulSoup(html, "html.parser").find_all("form"):
        if "j_spring_security_check" in form.get("action", ""):
            return {
                name: field["value"]
                for name, field in _parse_fields(form).items()
                if field["type"] not in ("checkbox", "radio")
            }
    return None


def _do_login(username: str, password: str) -> dict[str, Any]:
    login_url = _site_url(CFG["login_path"])
    try:
        r = _request("GET", login_url)
        r.raise_for_status()
        fields = _login_fields(r.text)
        if fields is None:
            return {"ok": False, "error": "login page does not contain the expected login form"}
        fields.update(username=username, password=password)
        r = _request(
            "POST",
            _site_url(CFG["login_post_path"]),
            data=fields,
            headers={"Referer": login_url, "Origin": CFG["base_url"]},
        )
        r.raise_for_status()
    except requests.RequestException as exc:
        return {"ok": False, "error": f"login request failed: {exc}"}

    if not _logged_in(r.text):
        lowered = r.text.lower()
        if any(m in lowered for m in ("captchablock", "defaultreal", "realperson")):
            return {
                "ok": False,
                "captcha_required": True,
                "error": (
                    "Pingala is asking for a CAPTCHA for this username after "
                    "failed attempts. Log in once in a browser to clear it, "
                    "or wait before retrying."
                ),
            }
        return {"ok": False, "error": "login rejected; check the username and password"}

    check = _check_login()
    if not check.get("logged_in"):
        return {"ok": False, "error": "login did not produce a session", "login_check": check}
    _state["csrf"] = None  # the token changes with the session
    page = _parse_page(r.text, r.url)
    return {
        "ok": True,
        "final_url": page["url"],
        "page_title": page["title"],
        "login_check": check,
        "summary": {
            "text": page["text"][:600],
            "tables": page["tables"],
            "links": page["links"][:20],
        },
    }


def _ensure_auth() -> dict[str, Any] | None:
    """None if logged in, re-logging in with the cached password if the
    session has expired; otherwise an error result."""
    check = _check_login()
    if check.get("logged_in"):
        return None
    if not check["reachable"]:
        return {"ok": False, "error": f"Pingala unreachable: {check['error']}"}
    if not _state["password"]:
        return {"ok": False, "needs_login": True, "error": "not logged in; call login() first"}
    result = _do_login(_state["username"], _state["password"])
    if result["ok"]:
        return None
    _state["password"] = ""  # repeated failures trigger the CAPTCHA
    return result


def _csrf(force: bool = False) -> dict[str, str]:
    """Spring Security CSRF header name and token from the landing page's
    meta tags, cached for 15 minutes."""
    cached = _state["csrf"]
    if cached and not force and time.time() - cached["ts"] < 900:
        return cached
    html = _request("GET", _site_url(CFG["login_check_path"])).text
    token = re.search(r'name="_csrf"\s+content="([^"]+)"', html)
    header = re.search(r'name="_csrf_header"\s+content="([^"]+)"', html)
    if not token:
        return {}
    _state["csrf"] = {
        "token": token.group(1),
        "header": header.group(1) if header else "X-CSRF-TOKEN",
        "ts": time.time(),
    }
    return _state["csrf"]


def _get_fragment(link: str, params: dict[str, str] | None = None) -> requests.Response:
    return _request(
        "GET",
        _portal_url(link),
        params=params,
        headers={**AJAX, "Referer": _site_url(CFG["login_check_path"])},
    )


def _parsed(r: requests.Response) -> dict[str, Any]:
    return {**_parse_page(r.text, r.url), "ok": r.status_code == 200, "status_code": r.status_code}


def _fragment(link: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    return _parsed(_get_fragment(link, params))


def _tables_and_text(link: str, params: dict[str, str] | None = None, limit: int = 1500) -> dict[str, Any]:
    page = _fragment(link, params)
    if not page["ok"]:
        return page
    return {"ok": True, "url": page["url"], "tables": page["tables"], "text": page["text"][:limit]}


def _menu() -> list[dict[str, str]]:
    """Every page in the portal menu as {link, name}, cached per login."""
    if _state["menu"]:
        return _state["menu"]
    html = _request("GET", _site_url(CFG["login_check_path"])).text
    load_form = r"javascript:loadForm(?:ext)?\('([^']+)'"
    names = {link: link for link in re.findall(load_form, html)}
    soup = BeautifulSoup(html, "html.parser")
    for a in soup.find_all("a", href=re.compile(load_form)):
        text = " ".join(a.get_text().split())
        if text:
            names[re.search(load_form, a["href"]).group(1)] = text
    for option in soup.find_all("option", value=re.compile(r"^\s*[a-zA-Z]")):
        text = " ".join(option.get_text().split())
        if text:
            names[option["value"].strip()] = text
    _state["menu"] = sorted(
        ({"link": k, "name": v} for k, v in names.items()), key=lambda i: i["name"].lower()
    )
    return _state["menu"]


def _current_semester() -> str:
    month = datetime.date.today().month
    if month >= 8:
        return "Odd"
    return "Even" if month <= 5 else "Summer"


# ---------------------------------------------------------------------------
# Session tools
# ---------------------------------------------------------------------------


def _dumps(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False)


def portal_tool(fn: Callable[..., dict[str, Any]]) -> Callable[..., str]:
    """Register fn as an MCP tool that needs a logged-in session. Request
    failures and refused URLs become {"ok": false, "error": ...}."""

    @functools.wraps(fn)
    def run(*args: Any, **kwargs: Any) -> str:
        try:
            return _dumps(_ensure_auth() or fn(*args, **kwargs))
        except (requests.RequestException, ValueError) as exc:
            return _dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"})

    run.__annotations__ = {**fn.__annotations__, "return": "str"}
    run.__signature__ = inspect.signature(fn).replace(return_annotation="str")
    return mcp.tool()(run)


@mcp.tool()
def status() -> str:
    """Check whether this server's Pingala session is logged in. Reports
    logged_in, final_url and page_title."""
    return _dumps(_check_login())


@mcp.tool()
def login(username: str = "", always_prompt: bool = False) -> str:
    """Log in to Pingala (IIT Kanpur campus portal).

    The user types the password into a prompt on their own machine; never
    ask for it in chat. Needs the IITK network or VPN.

    Args:
        username: Pingala username. Defaults to the configured one.
        always_prompt: ask for the password again even if one is cached or
            set in the environment (e.g. after a wrong password).
    """
    check = _check_login()
    if check.get("logged_in"):
        return _dumps({"ok": True, "already_logged_in": True, "status": check})
    if not check["reachable"]:
        return _dumps({"ok": False, "error": f"Pingala unreachable: {check['error']}"})
    user = username or _state["username"] or CFG["username"]
    if not user:
        return _dumps({"ok": False, "error": "no username: pass one or set PINGALA_USER"})
    if always_prompt or user != _state["username"]:
        _state["password"] = ""
    password = _state["password"]
    if not password and not always_prompt:
        password = os.environ.get("PINGALA_PASSWORD", "")
    try:
        password = password or ask_secret("Pingala password: ", f"Pingala login ({user})")
    except RuntimeError as exc:
        return _dumps({"ok": False, "error": str(exc)})

    result = _do_login(user, password)
    _state["username"] = user
    _state["password"] = password if result["ok"] and CFG["cache_password"] else ""
    return _dumps(result)


@mcp.tool()
def logout() -> str:
    """Log out of Pingala and forget the cached password."""
    outcome: dict[str, Any] = {}
    try:
        csrf = _csrf(force=True)
        r = _request(
            "POST",
            _site_url(CFG["logout_path"]),
            data={"_csrf": csrf["token"]} if csrf else {},
            headers={csrf["header"]: csrf["token"]} if csrf else {},
        )
        outcome["logout_requested"] = r.ok
    except requests.RequestException as exc:
        outcome.update(logout_requested=False, error=str(exc))
    outcome["status_after"] = _check_login()
    _reset_state()
    return _dumps(outcome)


@portal_tool
def keepalive() -> dict[str, Any]:
    """Keep the Pingala session alive, logging in again with the cached
    password if it has expired. Reports needs_login if it cannot."""
    return {"ok": True, "logged_in": True}


# ---------------------------------------------------------------------------
# General page tools
# ---------------------------------------------------------------------------


@portal_tool
def dashboard() -> dict[str, Any]:
    """Get the Pingala landing page: text, tables (uploaded files, dues,
    receipts), forms and links."""
    return _parsed(_request("GET", _site_url(CFG["login_check_path"])))


@portal_tool
def menu() -> dict[str, Any]:
    """List every page in the Pingala menu as {link, name}, e.g. link
    'listViewTimetable' is 'Check Timetable'. Pass a link to navigate()."""
    items = _menu()
    return {"ok": True, "count": len(items), "pages": items}


@portal_tool
def navigate(link: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    """Open a Pingala page by its menu link ID (from menu()) and return its
    title, text, tables, forms and links. Works for any portal page, such as
    leave applications, add/drop, scholarships or gate passes.

    `params` becomes the query string, e.g. {"pk": "123"}."""
    return _fragment(link, params)


@portal_tool
def get_page(path: str) -> dict[str, Any]:
    """Fetch a Pingala page by path (e.g. /IITK-0/somepage) or full Pingala
    URL and return its title, text, tables, forms and links."""
    return _parsed(_request("GET", _site_url(path)))


@portal_tool
def raw_page(path: str, max_chars: int = 150000, referer: str = "") -> dict[str, Any]:
    """Fetch a Pingala page and return its unparsed HTML or JSON, including
    scripts, cut to max_chars. Use it to find AJAX endpoints and hidden
    markup that get_page() and navigate() leave out.

    Args:
        referer: Referer header. Some AJAX endpoints return an empty body
            unless it names the page that calls them.
    """
    r = _request(
        "GET", _site_url(path), headers={**AJAX, **({"Referer": referer} if referer else {})}
    )
    return {
        "ok": r.status_code == 200,
        "url": r.url,
        "status_code": r.status_code,
        "length": len(r.text),
        "html": r.text[:max_chars],
    }


@portal_tool
def submit_form(
    path: str,
    values: dict[str, str | list[str]],
    form_action: str = "",
    method: str = "",
    action_url: str = "",
) -> dict[str, Any]:
    """Fill and submit a form on a Pingala page. This changes real records,
    so confirm the values with the user first.

    Loads the page at `path` (a menu link such as 'addLodgeComplaint', or a
    path or full URL), puts `values` over the form's current values, submits
    it and returns the resulting page. Hidden fields and the CSRF token are
    kept. Use navigate() first to see the fields.

    Args:
        form_action: pick the form whose action contains this text. The
            first form is used by default.
        method: override the form's method.
        action_url: submit to this address instead of the form's action, for
            pages whose JavaScript posts elsewhere (e.g.
            'saveHssAllotedCourses').
    """
    if path.startswith(("http://", "https://", "/")):
        page = _parsed(_request("GET", _site_url(path)))
    else:
        page = _fragment(path)
    if not page["ok"]:
        return page
    form = next(
        (
            f
            for f in page["forms"]
            if form_action.lower() in f["action"].lower() and "logout" not in f["action"].lower()
        ),
        None,
    )
    if form is None:
        return {
            "ok": False,
            "error": f"no form matching {form_action!r}" if form_action else "page has no form",
            "available_forms": [f["action"] for f in page["forms"]],
        }

    data = {
        name: field["value"]
        for name, field in form["fields"].items()
        if field["type"] != "file" and field["value"] != []
    }
    data.update(values)
    http_method = (method or form["method"]).upper()
    if action_url and not action_url.startswith(("http://", "https://")):
        target = _portal_url(action_url)
    else:
        target = _site_url(action_url or form["action"])

    def send(csrf: dict[str, str]) -> requests.Response:
        headers = {**AJAX, "Referer": page["url"]}
        if csrf:
            headers[csrf["header"]] = csrf["token"]
        if http_method == "GET":
            return _request("GET", target, params=data, headers=headers)
        body = {"_csrf": csrf["token"], **data} if csrf else data
        return _request(http_method, target, data=body, headers=headers)

    r = send(_csrf())
    if r.status_code == 403:
        r = send(_csrf(force=True))
    r.raise_for_status()
    return {**_parsed(r), "response_body": r.text[:2000], "submitted": data}


@portal_tool
def discover(query: str = "", max_pages: int = 15) -> dict[str, Any]:
    """Open the menu pages whose name or link contains `query` (e.g.
    'scholarship') and return an excerpt of each. An empty query lists the
    menu."""
    items = _menu()
    if not query:
        return {"ok": True, "pages": items}
    q = query.lower()
    matched = [i for i in items if q in i["name"].lower() or q in i["link"].lower()]
    results = []
    for item in matched[: max(1, min(max_pages, 25))]:
        if "logout" in item["link"].lower():
            continue
        page = _fragment(item["link"])
        if page["ok"] and page["logged_in"]:
            results.append(
                {
                    **item,
                    "url": page["url"],
                    "title": page["title"],
                    "text": page["text"][:400],
                    "tables": page["tables"][:3],
                    "form_actions": [f["action"] for f in page["forms"]][:5],
                }
            )
    return {"ok": True, "matched": len(matched), "fetched": len(results), "pages": results}


# ---------------------------------------------------------------------------
# Student data tools
# ---------------------------------------------------------------------------


@portal_tool
def timetable(session: str = "", semester: str = "") -> dict[str, Any]:
    """Get the course timetable. The reply holds the first 100 rows; the
    complete list is saved as JSON at full_timetable_file.

    Args:
        session: academic session, e.g. '2026-2027'. Newest by default.
        semester: 'Odd', 'Even' or 'Summer'. Current one by default.
    """
    html = _get_fragment("listViewTimetable").text
    sessions = _select_options(html, "academic_session_pk")
    semesters = _select_options(html, "semester_master_pk")

    def pick(options: list[tuple[str, str]], wanted: str) -> tuple[str, str] | None:
        return next((o for o in options if wanted.lower() in o[1].lower() or wanted == o[0]), None)

    ses = pick(sessions, session)
    sem = pick(semesters, semester or _current_semester())
    if not ses or not sem:
        return {
            "ok": False,
            "error": "session/semester not found",
            "available": {
                "sessions": [t for _, t in sessions],
                "semesters": [t for _, t in semesters],
            },
        }

    r = _get_fragment(
        "listViewTimetable", {"academic_session_pk": ses[0], "semester_master_pk": sem[0]}
    )
    r.raise_for_status()
    page = _parse_page(r.text, r.url)
    pks = re.findall(r"(?:viewCourseContentDetail\?pk=|ViewCourseDetail\(')(\w+)", r.text)

    rows = [
        [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
        for tr in BeautifulSoup(r.text, "html.parser").find_all("tr")
    ]
    rows = [
        row for row in rows
        if len(row) >= 3 and any(re.search(r"\([A-Z]{2,3}\d+", cell) for cell in row)
    ]
    saved_to = ""
    if rows:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pingala"
        cache.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9]+", "_", f"{ses[1]}_{sem[1]}")
        out = cache / f"timetable_{name}.json"
        out.write_text(
            json.dumps({"session": ses[1], "semester": sem[1], "rows": rows}, ensure_ascii=False),
            encoding="utf-8",
        )
        saved_to = str(out)

    return {
        "ok": True,
        "session": ses[1],
        "semester": sem[1],
        "tables": page["tables"],
        "text": page["text"][:1500],
        "course_detail_pks": sorted(set(pks))[:40],
        "total_courses": len(rows),
        "full_timetable_file": saved_to,
    }


@portal_tool
def course_detail(pk: str) -> dict[str, Any]:
    """Get a course's content page (handout information) by its pk from
    timetable()."""
    return _fragment("viewCourseContentDetail", {"pk": pk})


@portal_tool
def attendance(from_date: str = "", to_date: str = "") -> dict[str, Any]:
    """Get attendance records: status, in and out times, device and approval
    for each day. Dates are DD-MM-YYYY and default to the last 30 days."""
    today = datetime.date.today()
    to_date = to_date or today.strftime("%d-%m-%Y")
    from_date = from_date or (today - datetime.timedelta(days=30)).strftime("%d-%m-%Y")
    r = _get_fragment("listMyAttendanceDetails", {"from_date": from_date, "to_date": to_date})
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
    r = _get_fragment("viewGradesToStudent", {"_": str(int(time.time() * 1000))})
    result = _parse_grades(r.text)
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
    Lodge a new one with submit_form('addLodgeComplaint', ...).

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
    return _fragment("viewLodgeComplaints", {"pk": pk})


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
    return _fragment("listStudentLeaveApplyNew")


@portal_tool
def nominee_details() -> dict[str, Any]:
    """Get the nominee details from the Student Form A records."""
    return _fragment("myNomineeDetails")


if __name__ == "__main__":
    mcp.run()
