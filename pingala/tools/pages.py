"""Tools that open or submit any portal page."""

from typing import Any

import requests

from ..app import portal_tool
from ..client import AJAX, portal, portal_url, site_url
from ..config import CFG
from ..parsing import parse_response


@portal_tool
def dashboard() -> dict[str, Any]:
    """Get the Pingala landing page: text, tables (uploaded files, dues,
    receipts), forms and links."""
    return parse_response(portal.request("GET", site_url(CFG["login_check_path"])))


@portal_tool
def menu() -> dict[str, Any]:
    """List every page in the Pingala menu as {link, name}, e.g. link
    'listViewTimetable' is 'Check Timetable'. Pass a link to navigate()."""
    items = portal.menu()
    return {"ok": True, "count": len(items), "pages": items}


@portal_tool
def navigate(link: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    """Open a Pingala page by its menu link ID (from menu()) and return its
    title, text, tables, forms and links. Works for any portal page, such as
    leave applications, add/drop, scholarships or gate passes.

    `params` becomes the query string, e.g. {"pk": "123"}."""
    return portal.fragment(link, params)


@portal_tool
def get_page(path: str) -> dict[str, Any]:
    """Fetch a Pingala page by path (e.g. /IITK-0/somepage) or full Pingala
    URL and return its title, text, tables, forms and links."""
    return parse_response(portal.request("GET", site_url(path)))


@portal_tool
def raw_page(path: str, max_chars: int = 150000, referer: str = "") -> dict[str, Any]:
    """Fetch a Pingala page and return its unparsed HTML or JSON, including
    scripts, cut to max_chars. Use it to find AJAX endpoints and hidden
    markup that get_page() and navigate() leave out.

    Args:
        referer: Referer header. Some AJAX endpoints return an empty body
            unless it names the page that calls them.
    """
    r = portal.request(
        "GET", site_url(path), headers={**AJAX, **({"Referer": referer} if referer else {})}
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
        page = parse_response(portal.request("GET", site_url(path)))
    else:
        page = portal.fragment(path)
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
        target = portal_url(action_url)
    else:
        target = site_url(action_url or form["action"])

    def send(csrf: dict[str, str]) -> requests.Response:
        headers = {**AJAX, "Referer": page["url"]}
        if csrf:
            headers[csrf["header"]] = csrf["token"]
        if http_method == "GET":
            return portal.request("GET", target, params=data, headers=headers)
        body = {"_csrf": csrf["token"], **data} if csrf else data
        return portal.request(http_method, target, data=body, headers=headers)

    r = send(portal.csrf())
    if r.status_code == 403:
        r = send(portal.csrf(force=True))
    r.raise_for_status()
    return {**parse_response(r), "response_body": r.text[:2000], "submitted": data}


@portal_tool
def discover(query: str = "", max_pages: int = 15) -> dict[str, Any]:
    """Open the menu pages whose name or link contains `query` (e.g.
    'scholarship') and return an excerpt of each. An empty query lists the
    menu."""
    items = portal.menu()
    if not query:
        return {"ok": True, "pages": items}
    q = query.lower()
    matched = [i for i in items if q in i["name"].lower() or q in i["link"].lower()]
    results = []
    for item in matched[: max(1, min(max_pages, 25))]:
        if "logout" in item["link"].lower():
            continue
        page = portal.fragment(item["link"])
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
