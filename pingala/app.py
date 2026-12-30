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

from mcp.types import ToolAnnotations

from .client import portal

mcp = _MCPServer("pingala")

READ_ONLY = ToolAnnotations(readOnlyHint=True)
# For the session tools, and for tools that open arbitrary portal links, since
# a link can perform an action on GET.
MAY_ACT = ToolAnnotations(readOnlyHint=False, destructiveHint=False)
CHANGES_RECORDS = ToolAnnotations(readOnlyHint=False, destructiveHint=True)


def dumps(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False)


def portal_tool(
    fn: Callable[..., dict[str, Any]] | None = None, *, annotations: ToolAnnotations = READ_ONLY
) -> Any:
    """Register fn as an MCP tool that needs a logged-in session. Request
    failures and refused URLs become {"ok": false, "error": ...}.

    Used bare (@portal_tool) or with annotations (@portal_tool(annotations=X))."""
    if fn is None:
        return functools.partial(portal_tool, annotations=annotations)

    @functools.wraps(fn)
    def run(*args: Any, **kwargs: Any) -> str:
        try:
            return dumps(portal.ensure_auth() or fn(*args, **kwargs))
        except (requests.RequestException, ValueError) as exc:
            return dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"})

    run.__annotations__ = {**fn.__annotations__, "return": "str"}
    run.__signature__ = inspect.signature(fn).replace(return_annotation="str")
    return mcp.tool(annotations=annotations)(run)
