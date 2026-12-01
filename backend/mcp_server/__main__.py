"""`python -m backend.mcp_server` 入口（stdio 传输）。"""

from ..core.logging import setup_mcp_logging
from . import mcp

# 在第一次工具调用前配置 stderr/文件日志。JSON-RPC 帧
# 走 stdout；这里的 handler 绝不能写 stdout。
setup_mcp_logging()

if __name__ == "__main__":
    mcp.run(transport="stdio")
