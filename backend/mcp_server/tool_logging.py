"""FastMCP 实例的统一工具调用日志。

为什么挂在 ToolManager 入口，而不是每个工具函数上：

`mcp` 1.27.2 的 FastMCP 没有工具调用 middleware 钩子。包里的 `middleware`
都是 Starlette HTTP/鉴权中间件。唯一的协议收敛点是 `ToolManager.call_tool`：
所有已注册工具——现在 28 个，以及以后新增的——都会经过它。所以在这里包一层
就能覆盖全部工具，不用改 `tools_read.py` / `tools_write.py` / `tools_ai.py`，
也不会有“未来新增工具忘了加装饰器”的风险。

每行携带什么（grep `mcp_tool=`）：

- `name=`     工具名
- `status=`   `ok` 或 `error`
- `duration_ms=` 工具调用前后的 wall time
- `user_id=`  参数里的租户（`user_id`），否则用 `SLIMTRACK_USER_ID`
              会话默认值，再否则 `unknown`
- `arg_summary=` 脱敏、截断后的参数摘要；密钥会被掩码，原值绝不打印
- `error=`     失败行上的异常类型

失败时 `logger.exception` 先写完整堆栈，再单独写一行结构化 `error`，异常
原样重新抛出。
"""

import logging
import os
import time
from typing import Any

from ..core.logging import setup_mcp_logging

logger = logging.getLogger("slimtrack.mcp")

_SECRET_KEYS = {
    "password", "passwd", "secret", "token", "access_token", "refresh_token",
    "authorization", "api_key", "apikey", "jwt_secret", "salt", "password_hash",
}

MAX_ARG_CHARS = 300
MAX_VALUE_CHARS = 80


def _redact_value(key: str, value: Any) -> Any:
    if str(key).lower() in _SECRET_KEYS:
        return "***"
    if isinstance(value, dict):
        return {k: _redact_value(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(f"[{i}]", v) for i, v in enumerate(value)]
    text = str(value)
    return text if len(text) <= MAX_VALUE_CHARS else text[: MAX_VALUE_CHARS - 3] + "..."


def _args_summary(arguments: dict[str, Any]) -> str:
    if not arguments:
        return ""
    parts = [f"{k}={_redact_value(k, v)}" for k, v in arguments.items()]
    joined = " ".join(parts)
    return joined if len(joined) <= MAX_ARG_CHARS else joined[: MAX_ARG_CHARS - 3] + "..."


def _resolve_user(arguments: dict[str, Any]) -> str:
    uid = arguments.get("user_id")
    if uid not in (None, ""):
        return str(uid)[:64]
    env_default = os.getenv("SLIMTRACK_USER_ID", "").strip()
    return env_default or "unknown"


def install_tool_logging(mcp) -> int:
    """包装 ToolManager 入口；返回已注册工具数量。

    幂等：第二次调用只报告当前工具数。
    """
    manager = mcp._tool_manager
    if getattr(manager, "_slimtrack_logging", False):
        return len(manager.list_tools())

    original_call_tool = manager.call_tool

    async def call_tool_with_logging(name: str, arguments: dict[str, Any] | None = None,
                                     context: Any = None,
                                     convert_result: bool = False) -> Any:
        started = time.perf_counter()
        args = arguments or {}
        uid = _resolve_user(args)
        args_summary = _args_summary(args)
        try:
            result = await original_call_tool(
                name, arguments, context=context, convert_result=convert_result
            )
            elapsed = (time.perf_counter() - started) * 1000
            logger.info(
                "mcp_tool= name=%s status=ok duration_ms=%.1f user_id=%s args=%s",
                name, elapsed, uid, args_summary,
                extra={"tool": name, "status": "ok", "duration_ms": round(elapsed, 1),
                       "user_id": uid, "arg_summary": args_summary},
            )
            return result
        except BaseException as exc:
            elapsed = (time.perf_counter() - started) * 1000
            cause = getattr(exc, "__cause__", None) or exc
            error_type = type(cause).__name__
            # 先打完整堆栈，再打结构化错误行。
            logger.exception(
                "mcp_tool= name=%s status=error user_id=%s args=%s",
                name, uid, args_summary,
                extra={"tool": name, "status": "error", "user_id": uid,
                       "arg_summary": args_summary},
            )
            logger.error(
                "mcp_tool= name=%s status=error error=%s duration_ms=%.1f "
                "user_id=%s args=%s",
                name, error_type, elapsed, uid, args_summary,
                extra={"tool": name, "status": "error", "error": error_type,
                       "duration_ms": round(elapsed, 1), "user_id": uid,
                       "arg_summary": args_summary},
            )
            raise

    manager.call_tool = call_tool_with_logging
    manager._slimtrack_logging = True

    # 独立 stdio 进程：在第一次工具调用之前挂上 stderr（+ 可选轮转文件）
    # handler。HTTP 嵌入场景里 root 已经有 handler，这里是空操作。
    # JSON-RPC 走 stdout；日志绝不写那里，协议流保持干净。
    setup_mcp_logging()
    logger.propagate = True

    return len(manager.list_tools())
