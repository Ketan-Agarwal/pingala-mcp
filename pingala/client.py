"""HTTP session with the portal: login, CSRF tokens and page requests."""

import re
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from .config import CFG
from .parsing import logged_in, login_fields, page_title, parse_menu, parse_page, parse_response

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 PingalaMCP/1.0"
)
AJAX = {"X-Requested-With": "XMLHttpRequest"}


def site_url(path_or_url: str) -> str:
    """Resolve a path against the site root. URLs on any other host are
    refused, so a page or prompt cannot make the server send form data or
    CSRF tokens elsewhere."""
    url = urljoin(CFG["base_url"] + "/", path_or_url)
    if urlsplit(url)[:2] != urlsplit(CFG["base_url"])[:2]:
        raise requests.exceptions.InvalidURL(
            f"refusing to contact {url}: only {CFG['base_url']} is allowed"
        )
    return url


def portal_url(link: str) -> str:
    """Resolve a menu link ID against the portal root (/IITK-0/)."""
    return site_url(CFG["login_path"].rsplit("/", 1)[0] + "/" + link.lstrip("/"))


class _Session(requests.Session):
    def get_redirect_target(self, resp: requests.Response) -> str | None:
        """Apply the host check to redirects too."""
        target = super().get_redirect_target(resp)
        return site_url(urljoin(resp.url, target)) if target else None


class Portal:
    """One user's session. The password is held only for re-login."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.session = _Session()
        self.session.headers["User-Agent"] = UA
        self.username = ""
        self.password = ""
        self._csrf: dict[str, Any] = {}
        self._menu: list[dict[str, str]] = []
        self.timetables: dict[tuple[str, str], dict[str, Any]] = {}

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        return self.session.request(
            method, url, timeout=CFG["timeout_seconds"], verify=CFG["verify_tls"], **kwargs
        )

    def check_login(self) -> dict[str, Any]:
        try:
            r = self.request("GET", site_url(CFG["login_check_path"]))
            r.raise_for_status()
        except requests.RequestException as exc:
            return {"reachable": False, "error": f"{type(exc).__name__}: {exc}"}
        return {
            "reachable": True,
            "logged_in": logged_in(r.text),
            "final_url": r.url,
            "page_title": page_title(BeautifulSoup(r.text, "html.parser")),
        }

    def login(self, username: str, password: str) -> dict[str, Any]:
        login_url = site_url(CFG["login_path"])
        try:
            r = self.request("GET", login_url)
            r.raise_for_status()
            fields = login_fields(r.text)
            if fields is None:
                return {"ok": False, "error": "login page does not contain the expected login form"}
            fields.update(username=username, password=password)
            r = self.request(
                "POST",
                site_url(CFG["login_post_path"]),
                data=fields,
                headers={"Referer": login_url, "Origin": CFG["base_url"]},
            )
            r.raise_for_status()
        except requests.RequestException as exc:
            return {"ok": False, "error": f"login request failed: {exc}"}

        if not logged_in(r.text):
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

        check = self.check_login()
        if not check.get("logged_in"):
            return {"ok": False, "error": "login did not produce a session", "login_check": check}
        self._csrf = {}  # the token changes with the session
        page = parse_page(r.text, r.url)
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

    def ensure_auth(self) -> dict[str, Any] | None:
        """None if logged in, re-logging in with the cached password if the
        session has expired; otherwise an error result."""
        check = self.check_login()
        if check.get("logged_in"):
            return None
        if not check["reachable"]:
            return {"ok": False, "error": f"Pingala unreachable: {check['error']}"}
        if not self.password:
            return {"ok": False, "needs_login": True, "error": "not logged in; call login() first"}
        result = self.login(self.username, self.password)
        if result["ok"]:
            return None
        self.password = ""  # repeated failures trigger the CAPTCHA
        return result

    def csrf(self, force: bool = False) -> dict[str, str]:
        """Spring Security CSRF header name and token from the landing page's
        meta tags, cached for 15 minutes."""
        cached = self._csrf
        if cached and not force and time.time() - cached["ts"] < 900:
            return cached
        html = self.request("GET", site_url(CFG["login_check_path"])).text
        token = re.search(r'name="_csrf"\s+content="([^"]+)"', html)
        header = re.search(r'name="_csrf_header"\s+content="([^"]+)"', html)
        if not token:
            return {}
        self._csrf = {
            "token": token.group(1),
            "header": header.group(1) if header else "X-CSRF-TOKEN",
            "ts": time.time(),
        }
        return self._csrf

    def get_fragment(self, link: str, params: dict[str, str] | None = None) -> requests.Response:
        return self.request(
            "GET",
            portal_url(link),
            params=params,
            headers={**AJAX, "Referer": site_url(CFG["login_check_path"])},
        )

    def fragment(self, link: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        return parse_response(self.get_fragment(link, params))

    def menu(self) -> list[dict[str, str]]:
        """The portal menu, cached per login."""
        if not self._menu:
            self._menu = parse_menu(self.request("GET", site_url(CFG["login_check_path"])).text)
        return self._menu


portal = Portal()
