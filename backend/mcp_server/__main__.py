"""`python -m backend.mcp_server` entry point (stdio transport)."""

from ..logging_setup import setup_mcp_logging
from . import mcp

# Configure stderr/file logging before the first tool call. JSON-RPC frames
# ride stdout; no handler here may write to it.
setup_mcp_logging()

if __name__ == "__main__":
    mcp.run(transport="stdio")
