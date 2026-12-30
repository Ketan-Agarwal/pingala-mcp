"""Tools that open or submit any portal page."""

from typing import Any

import requests

from ..app import CHANGES_RECORDS, MAY_ACT, portal_tool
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


@portal_tool(annotations=MAY_ACT)
def navigate(link: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    """Open a Pingala page by its menu link ID (from menu()) and return its
    title, text, tables, forms and links. Works for any portal page, such as
    leave applications, add/drop, scholarships or gate passes.

    `params` becomes the query string, e.g. {"pk": "123"}."""
    return portal.fragment(link, params)


@portal_tool(annotations=MAY_ACT)
def get_page(path: str) -> dict[str, Any]:
    """Fetch a Pingala page by path (e.g. /IITK-0/somepage) or full Pingala
    URL and return its title, text, tables, forms and links."""
    return parse_response(portal.request("GET", site_url(path)))


@portal_tool(annotations=MAY_ACT)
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


def _listed(value: str | list[str]) -> list[str]:
    return value if isinstance(value, list) else [value]


def _prepare(
    path: str,
    values: dict[str, str | list[str]],
    form_action: str,
    method: str,
    action_url: str,
) -> dict[str, Any]:
    """Load the page and work out the request a submission would send. The
    preview and the real submission both use this, so they match. Returns an
    error result, or the page, form, data, method and target, plus the
    changes and unknown fields."""
    if path.startswith(("http://", "https://", "/")):
        page = parse_response(portal.request("GET", site_url(path)))
    else:
        page = portal.fragment(path)
    if not page["ok"]:
        return page
    candidates = [
        f
        for f in page["forms"]
        if form_action.lower() in f["action"].lower() and "logout" not in f["action"].lower()
    ]
    if not candidates:
        return {
            "ok": False,
            "error": f"no form matching {form_action!r}" if form_action else "page has no form",
            "available_forms": [f["action"] for f in page["forms"]],
        }

    # Pages can hold several forms with the same action; max() keeps the first on a tie
    form = max(candidates, key=lambda f: sum(name in f["fields"] for name in values))
    fields = form["fields"]
    files = [name for name, field in fields.items() if field["type"] == "file"]
    if refused := [name for name in files if name in values]:
        return {"ok": False, "error": f"files cannot be uploaded: {', '.join(refused)}"}
    values = {name: value for name, value in values.items() if name != "_csrf"}
    data = {
        name: field["value"]
        for name, field in fields.items()
        if name not in files and field["value"] != []
    }
    data.update(values)
    http_method = (method or form["method"]).upper()
    if http_method == "GET":
        data.pop("_csrf", None)  # it would end up in the address
        if not action_url and form["action"] == page["url"]:
            return {
                "ok": False,
                "error": (
                    "this form has no address of its own, so sending it would only reload "
                    "the page. The page's script submits it: find the address with "
                    "raw_page() and pass it as action_url, usually with method='POST'"
                ),
            }
    if action_url and not action_url.startswith(("http://", "https://")):
        target = portal_url(action_url)
    else:
        target = site_url(action_url or form["action"])
    return {
        "ok": True,
        "page": page,
        "data": data,
        "method": http_method,
        "target": target,
        "changes": {
            name: {"from": fields[name]["value"], "to": value}
            for name, value in values.items()
            if name in fields and _listed(value) != _listed(fields[name]["value"])
        },
        "unknown_fields": [name for name in values if name not in fields],
        "files_not_sent": files,
    }


@portal_tool(annotations=CHANGES_RECORDS)
def submit_form(
    path: str,
    values: dict[str, str | list[str]],
    form_action: str = "",
    method: str = "",
    action_url: str = "",
    dry_run: bool = True,
) -> dict[str, Any]:
    """Fill and submit a form on a Pingala page. This changes real records.
    Preview first: call with dry_run=True (the default), show the user the
    changes, and only after they confirm call again with dry_run=False.

    Loads the page at `path` (a menu link such as 'addLodgeComplaint', or a
    path or full URL), puts `values` over the form's current values, submits
    it and returns the resulting page. Hidden fields are kept. Use navigate()
    first to see the fields.

    Args:
        values: field names and their new values.
        form_action: only consider forms whose action contains this text.
            Of those, the one with the most fields named in `values` is
            used, or the first if none stands out.
        method: override the form's method.
        action_url: submit to this address instead of the form's action, for
            pages whose JavaScript posts elsewhere (e.g.
            'saveHssAllotedCourses').
        dry_run: True shows what would be sent without sending it; False
            submits.
    """
    plan = _prepare(path, values, form_action, method, action_url)
    if not plan["ok"]:
        return plan
    data, http_method, target = plan["data"], plan["method"], plan["target"]
    shown = {name: value for name, value in data.items() if name != "_csrf"}
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "message": "nothing was sent; call again with dry_run=false to submit",
            "method": http_method,
            "target": target,
            "values": shown,
            "changes": plan["changes"],
            "unknown_fields": plan["unknown_fields"],
            "files_not_sent": plan["files_not_sent"],
        }

    def send(csrf: dict[str, str]) -> requests.Response:
        headers = {**AJAX, "Referer": plan["page"]["url"]}
        if csrf:
            headers[csrf["header"]] = csrf["token"]
        if http_method == "GET":
            return portal.request("GET", target, params=data, headers=headers)
        body = {**data, "_csrf": csrf["token"]} if csrf else data
        return portal.request(http_method, target, data=body, headers=headers)

    r = send(portal.csrf())
    if r.status_code == 403:
        r = send(portal.csrf(force=True))
    r.raise_for_status()
    return {**parse_response(r), "response_body": r.text[:2000], "submitted": shown}


@portal_tool(annotations=MAY_ACT)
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
