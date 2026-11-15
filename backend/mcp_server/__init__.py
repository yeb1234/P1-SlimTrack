"""SlimTrack MCP server (v2).

Information architecture:
- resources.py  — background context the client can attach (profile, today, dietary, trends)
- tools_read.py — one tool per business question ("我最近瘦了吗"), readOnlyHint
- tools_write.py— idempotent record/update actions
- tools_ai.py   — LLM-backed analysis; gathers its own context
- prompts.py    — reusable task templates with real data embedded

Importing this package registers everything on the shared `mcp` instance.
"""

from .server import mcp

# Side-effect imports: decorators register tools/resources/prompts.
from . import tools_read, tools_write, tools_ai, resources, prompts  # noqa: E402,F401

__all__ = ["mcp"]
