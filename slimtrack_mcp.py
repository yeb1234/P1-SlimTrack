"""SlimTrack MCP Server — standalone entry point, works from any directory."""

import sys, os

# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend.mcp_server import mcp

if __name__ == "__main__":
    mcp.run(transport="stdio")
