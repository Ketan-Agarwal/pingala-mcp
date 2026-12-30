"""Run the Pingala MCP server: `pingala-mcp` or `python -m pingala`."""

import pingala.tools  # noqa: F401  (importing registers the tools)
from pingala.app import mcp


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
