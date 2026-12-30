import asyncio

import pingala.tools  # noqa: F401  registers every tool
from pingala.app import mcp


def _hints() -> dict[str, dict]:
    """Annotation hints per tool, keyed by their camelCase names, which both
    SDK versions produce with by_alias."""
    tools = asyncio.run(mcp.list_tools())
    return {
        t.name: t.annotations.model_dump(by_alias=True) if t.annotations else {} for t in tools
    }


def test_submit_form_is_the_only_destructive_tool():
    destructive = {name for name, hints in _hints().items() if hints.get("destructiveHint")}
    assert destructive == {"submit_form"}


def test_only_these_tools_are_not_read_only():
    not_read_only = {
        name for name, hints in _hints().items() if hints.get("readOnlyHint") is not True
    }
    assert not_read_only == {
        "login", "logout", "navigate", "get_page", "raw_page", "discover", "submit_form"
    }
