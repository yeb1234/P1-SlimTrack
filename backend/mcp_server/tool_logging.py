"""Central tool-call logging for the FastMCP instance.

Why this lives on the ToolManager entry and not on each tool function:

`mcp` 1.27.2 FastMCP has no tool-call middleware hook. The `middleware`
references in the package are Starlette HTTP/auth middleware only. The single
protocol choke point is `ToolManager.call_tool`: every registered tool — the
28 shipped now and any added later — passes through it, so one wrapper here
covers all tools without editing `tools_read.py` / `tools_write.py` /
`tools_ai.py` and without the risk of a future tool being added without a
decorator.

What each line carries (grep `mcp_tool=`):

- `name=`     tool name
- `status=`   `ok` or `error`
- `duration_ms=` wall time around the tool call
- `user_id=`  tenant from the arguments (`user_id`), else the
              `SLIMTRACK_USER_ID` session default, else `unknown`
- `arg_summary=` redacted, truncated argument summary; secrets are masked,
               the raw value is never printed
- `error=`     exception type on the failure line

On failure `logger.exception` writes the full stack first, then a separate
structured `error` line, and the exception is re-raised unchanged.
"""

import logging
import os
import time
from typing import Any

from ..logging_setup import setup_mcp_logging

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
    """Wrap the ToolManager entry; return the number of registered tools.

    Idempotent: a second call only reports the current tool count.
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
            # Full stack first, then the structured error line.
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

    # Standalone stdio process: attach stderr (+ optional rotated file) handlers
    # before the first tool call. In the HTTP embedding case the root already
    # has handlers and this is a no-op. JSON-RPC rides stdout; logs never go
    # there, so the protocol stream stays clean.
    setup_mcp_logging()
    logger.propagate = True

    return len(manager.list_tools())
