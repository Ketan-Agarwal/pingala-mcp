"""Tools that manage the login session."""

import os
from typing import Any

import requests

from ..app import READ_ONLY, MAY_ACT, dumps, mcp, portal_tool
from ..client import portal, site_url
from ..config import CFG
from ..prompt import ask_password


@mcp.tool(annotations=READ_ONLY)
def status() -> str:
    """Check whether this server's Pingala session is logged in. Reports
    logged_in, final_url and page_title."""
    return dumps(portal.check_login())


@mcp.tool(annotations=MAY_ACT)
def login(username: str = "", always_prompt: bool = False) -> str:
    """Log in to Pingala (IIT Kanpur campus portal).

    The user types the password into a prompt on their own machine; never
    ask for it in chat. Needs the IITK network or VPN.

    Args:
        username: Pingala username. Defaults to the configured one.
        always_prompt: ask for the password again even if one is cached or
            set in the environment (e.g. after a wrong password).
    """
    check = portal.check_login()
    if check.get("logged_in"):
        return dumps({"ok": True, "already_logged_in": True, "status": check})
    if not check["reachable"]:
        return dumps({"ok": False, "error": f"Pingala unreachable: {check['error']}"})
    user = username or portal.username or CFG["username"]
    if not user:
        return dumps({"ok": False, "error": "no username: pass one or set PINGALA_USER"})
    if always_prompt or user != portal.username:
        portal.password = ""
    password = portal.password
    if not password and not always_prompt:
        password = os.environ.get("PINGALA_PASSWORD", "")
    try:
        password = password or ask_password(user)
    except RuntimeError as exc:
        return dumps({"ok": False, "error": str(exc)})

    result = portal.login(user, password)
    portal.username = user
    portal.password = password if result["ok"] and CFG["cache_password"] else ""
    return dumps(result)


@mcp.tool(annotations=MAY_ACT)
def logout() -> str:
    """Log out of Pingala and forget the cached password."""
    outcome: dict[str, Any] = {}
    try:
        csrf = portal.csrf(force=True)
        r = portal.request(
            "POST",
            site_url(CFG["logout_path"]),
            data={"_csrf": csrf["token"]} if csrf else {},
            headers={csrf["header"]: csrf["token"]} if csrf else {},
        )
        outcome["logout_requested"] = r.ok
    except requests.RequestException as exc:
        outcome.update(logout_requested=False, error=str(exc))
    outcome["status_after"] = portal.check_login()
    portal.reset()
    return dumps(outcome)


@portal_tool
def keepalive() -> dict[str, Any]:
    """Keep the Pingala session alive, logging in again with the cached
    password if it has expired. Reports needs_login if it cannot."""
    return {"ok": True, "logged_in": True}
