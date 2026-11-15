"""`python -m backend.mcp_server` entry point (stdio transport)."""

from . import mcp

if __name__ == "__main__":
    mcp.run(transport="stdio")
