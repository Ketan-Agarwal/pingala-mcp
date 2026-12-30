#!/usr/bin/env python3
"""Start the Pingala MCP server from this checkout. See README.md for setup."""

# /// script
# requires-python = ">=3.11"
# dependencies = ["pingala-mcp"]
#
# [tool.uv.sources]
# pingala-mcp = { path = ".", editable = true }
# ///

from pingala.__main__ import main

if __name__ == "__main__":
    main()
