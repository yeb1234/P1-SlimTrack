"""SlimTrack MCP Server — standalone entry point, works from any directory."""

import sys, os

# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend.logging_setup import setup_mcp_logging
from backend.mcp_server import mcp

# stderr/file logging before the first tool call; stdout stays JSON-RPC only.
setup_mcp_logging()

if __name__ == "__main__":
    mcp.run(transport="stdio")
