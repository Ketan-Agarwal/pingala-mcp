"""The MCP server object and the decorator for tools that need a login."""

import functools
import inspect
import json
from collections.abc import Callable
from typing import Any

import requests

try:  # MCP SDK v1
    from mcp.server.fastmcp import FastMCP as _MCPServer
except ModuleNotFoundError:  # MCP SDK v2 (FastMCP renamed to MCPServer)
    from mcp.server.mcpserver import MCPServer as _MCPServer

from .client import portal

mcp = _MCPServer("pingala")


def dumps(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False)


def portal_tool(fn: Callable[..., dict[str, Any]]) -> Callable[..., str]:
    """Register fn as an MCP tool that needs a logged-in session. Request
    failures and refused URLs become {"ok": false, "error": ...}."""

    @functools.wraps(fn)
    def run(*args: Any, **kwargs: Any) -> str:
        try:
            return dumps(portal.ensure_auth() or fn(*args, **kwargs))
        except (requests.RequestException, ValueError) as exc:
            return dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"})

    run.__annotations__ = {**fn.__annotations__, "return": "str"}
    run.__signature__ = inspect.signature(fn).replace(return_annotation="str")
    return mcp.tool()(run)
