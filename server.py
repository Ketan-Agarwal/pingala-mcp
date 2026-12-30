#!/usr/bin/env python3
"""Start the Pingala MCP server. See README.md for setup."""

# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.2.0", "requests>=2.31.0", "beautifulsoup4>=4.12.0"]
# ///

import pingala.tools  # noqa: F401  (registers the tools)
from pingala.app import mcp

if __name__ == "__main__":
    mcp.run()
