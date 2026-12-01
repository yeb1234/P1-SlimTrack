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

# 副作用导入：装饰器会注册工具/资源/提示词。
from . import tools_read, tools_write, tools_ai, resources, prompts  # noqa: E402,F401

# 等上面所有工具注册完，再包一层 ToolManager，
# 让 mcp_tool= 行覆盖完整工具集。
from .tool_logging import install_tool_logging  # noqa: E402

TOOL_COUNT = install_tool_logging(mcp)

__all__ = ["mcp", "TOOL_COUNT"]
