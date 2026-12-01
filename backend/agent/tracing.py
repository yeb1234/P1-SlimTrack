"""SlimTrack 的 Langfuse tracing，带强制的空操作兜底。

设计约束：

* 可观测性绝不能弄坏产品。SDK 缺失、key 未配置或 Langfuse 服务宕机时，
  这里的每个辅助函数都退化为空操作上下文管理器，而不是把异常抛进请求路径。
* 服务端是 Langfuse v4（events/OTel 摄取）。固定使用 5.x SDK 通过 OTel
  发送 span；该模式下没有旧的 ``/api/public/traces`` 端点，所以验证走
  UI / v2 observation API。
* 提示词包含健康数据。因此内容捕获是可配置的，每个导出 payload 都经过
  ``mask`` 去掉凭证。
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from contextlib import contextmanager
from typing import Any, Iterable, Optional

from backend.core.config import (
    LANGFUSE_BASE_URL,
    LANGFUSE_CAPTURE_CONTENT,
    LANGFUSE_ENABLED,
    LANGFUSE_ENVIRONMENT,
    LANGFUSE_MAX_TEXT_CHARS,
    LANGFUSE_PUBLIC_KEY,
    LANGFUSE_RELEASE,
    LANGFUSE_SAMPLE_RATE,
    LANGFUSE_SECRET_KEY,
)

logger = logging.getLogger("slimtrack.tracing")

_CLIENT = None
_INIT_TRIED = False
# 这台机器的系统时钟走本地 CMOS（w32tm 没有可靠时间源），长 LLM 调用
# 期间 wall time 可能跳变，OTel 时间戳就会产生负延迟。把 span 时间戳
# 统一锚定到单调时钟，再把经过时间映射到这个锚点：
# 时钟跳变时持续时间仍然真实。
_CLOCK_ANCHOR_WALL_NS = time.time_ns()
_CLOCK_ANCHOR_MONO_NS = time.perf_counter_ns()
_STATUS = {
    "enabled": bool(
        LANGFUSE_ENABLED and LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY
    ),
    "environment": LANGFUSE_ENVIRONMENT,
    "base_url": LANGFUSE_BASE_URL,
    "initialized": False,
    "auth_ok": None,
    "last_error": "",
}

_SECRET_KEYS = {
    "password", "passwd", "secret", "token", "access_token", "refresh_token",
    "authorization", "api_key", "apikey", "jwt_secret", "salt", "password_hash",
    "langfuse_secret_key", "langfuse_public_key", "llm_api_key",
    "bailian_mcp_api_key",
}
_SECRET_PATTERN = re.compile(
    r"\b(?:sk|pk)-(?:lf-)?[A-Za-z0-9][A-Za-z0-9_-]{7,}\b|"
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}",
    re.IGNORECASE,
)


def enabled() -> bool:
    """只有 tracing 开启且两把 key 都存在时才为 True。"""
    return bool(_STATUS["enabled"])


def status() -> dict:
    """给 /ready 和日志用的无密钥状态。"""
    return dict(_STATUS)


def _mask(data: Any) -> Any:
    """Langfuse 导出 payload 前先脱敏凭证。

    SDK 以 ``mask(data=...)`` 调用它；参数名是契约的一部分，不是装饰。
    """
    value = data
    if isinstance(value, dict):
        return {
            key: ("***" if str(key).lower() in _SECRET_KEYS else _mask(item))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_mask(item) for item in value]
    if isinstance(value, str):
        return _SECRET_PATTERN.sub("***", value)
    return value


def _init_client():
    """只创建一次 SDK 客户端；绝不向调用方抛异常。"""
    global _CLIENT, _INIT_TRIED
    if _INIT_TRIED:
        return _CLIENT
    _INIT_TRIED = True
    if not enabled():
        logger.info(
            "langfuse= status=disabled enabled=%s keys_present=%s",
            LANGFUSE_ENABLED, bool(LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY),
        )
        return None
    try:
        from langfuse import Langfuse

        _CLIENT = Langfuse(
            public_key=LANGFUSE_PUBLIC_KEY,
            secret_key=LANGFUSE_SECRET_KEY,
            base_url=LANGFUSE_BASE_URL,
            environment=LANGFUSE_ENVIRONMENT,
            release=LANGFUSE_RELEASE or None,
            sample_rate=LANGFUSE_SAMPLE_RATE,
            timeout=5,
            mask=_mask,
        )
        _STATUS["initialized"] = True
        logger.info(
            "langfuse= status=initialized base_url=%s environment=%s sample_rate=%s",
            LANGFUSE_BASE_URL, LANGFUSE_ENVIRONMENT, LANGFUSE_SAMPLE_RATE,
        )
    except Exception as exc:  # 缺包、配置错误、URL 错误……
        _STATUS["last_error"] = f"{type(exc).__name__}: {exc}"[:300]
        logger.warning("langfuse= status=init_failed error=%s", _STATUS["last_error"])
        _CLIENT = None
    return _CLIENT


def _client():
    return _init_client()


def startup() -> bool:
    """初始化并校验凭证。不会长时间阻塞启动。"""
    global _STATUS
    client = _client()
    if client is None:
        return False
    try:
        ok = bool(client.auth_check())
    except Exception as exc:
        ok = False
        _STATUS["last_error"] = f"{type(exc).__name__}: {exc}"[:300]
        logger.warning("langfuse= status=auth_failed error=%s", _STATUS["last_error"])
    _STATUS["auth_ok"] = ok
    if ok:
        logger.info("langfuse= status=ready environment=%s", LANGFUSE_ENVIRONMENT)
    return ok


def shutdown() -> None:
    """进程关闭时刷新排队的 span。"""
    client = _CLIENT
    if client is None:
        return
    try:
        client.flush()
        logger.info("langfuse= status=flushed")
    except Exception as exc:
        logger.warning("langfuse= status=flush_failed error=%s", type(exc).__name__)


# ── payload 辅助函数 ─────────────────────────────────────────────────────

def truncate_text(value: Any, limit: Optional[int] = None) -> str:
    """返回截断到 ``limit`` 字符以内的字符串。

    Langfuse 默认保留完整提示词，这对健康数据和 14 天报告上下文都是错误的默认。
    截断会带标记，UI 不会假装捕获的文本是完整的。
    """
    if not LANGFUSE_CAPTURE_CONTENT:
        return "[content capture disabled]"
    text = value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, default=str
    )
    max_chars = int(limit or LANGFUSE_MAX_TEXT_CHARS)
    if len(text) <= max_chars:
        return text
    return f"{text[:max_chars]}…[truncated {len(text) - max_chars} chars]"


def message_snapshot(messages: Iterable[Any], limit: Optional[int] = None) -> list[dict]:
    """把 LangChain 消息转成紧凑、可读的聊天记录。"""
    items = list(messages)
    if not items:
        return []
    total = int(limit or LANGFUSE_MAX_TEXT_CHARS)
    # 保持 system prompt 可读，但把大部分预算留给
    # 真正的用户轮次：system prompt 会带完整档案。
    per_message = max(240, min(1600, total // max(1, len(items))))
    role_map = {"human": "user", "ai": "assistant", "system": "system",
                "tool": "tool", "function": "function"}
    snapshot = []
    for message in items:
        role = role_map.get(getattr(message, "type", ""), "user")
        content = getattr(message, "content", "")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False, default=str)
        snapshot.append({"role": role, "content": truncate_text(content, per_message)})
    return snapshot


def usage_details(prompt_tokens: Any, completion_tokens: Any) -> Optional[dict]:
    """构建 Langfuse 用量明细，缺失数字绝不编造。"""
    valid_prompt = isinstance(prompt_tokens, int) and not isinstance(prompt_tokens, bool)
    valid_completion = isinstance(completion_tokens, int) and not isinstance(completion_tokens, bool)
    if valid_prompt and valid_completion:
        return {
            "input": prompt_tokens,
            "output": completion_tokens,
            "total": prompt_tokens + completion_tokens,
        }
    return None


def session_id(user_id: str) -> str:
    """把一个租户的多轮对话归入同一个 Langfuse session。"""
    return f"slimtrack:{user_id}"[:200]


# ── 空操作句柄 ───────────────────────────────────────────────────────────

class _NullHandle:
    def update(self, **_kwargs) -> None:
        return None

    def error(self, _exc: BaseException) -> None:
        return None


class _Handle:
    def __init__(self, observation):
        self._observation = observation

    def update(self, **kwargs) -> None:
        clean = {key: value for key, value in kwargs.items() if value is not None}
        if not clean:
            return
        try:
            self._observation.update(**clean)
        except Exception:
            logger.debug("langfuse= observation_update_failed", exc_info=True)

    def error(self, exc: BaseException) -> None:
        status = getattr(exc, "status_code", None)
        if status is None:
            status = getattr(getattr(exc, "response", None), "status_code", None)
        detail = _SECRET_PATTERN.sub("***", str(exc))[:240]
        message = type(exc).__name__
        if status is not None:
            message += f" (HTTP {status})"
        if detail:
            message += f": {detail}"
        self.update(level="ERROR", status_message=message[:500])


def _monotonic_wall_ns() -> int:
    """形状像 wall clock、但不会倒退的时间戳。"""
    return _CLOCK_ANCHOR_WALL_NS + (time.perf_counter_ns() - _CLOCK_ANCHOR_MONO_NS)


def _stamp(observation, *, end: bool) -> None:
    """把 SDK span 的 OTel 时间戳固定到单调时钟锚点。

    langfuse 5.2.0 包了一层 ``opentelemetry.sdk.trace._Span``；公开 OTel API
    没法传显式开始时间，所以这里直接改导出器读取的两个私有字段。字段不存在
    就跳过：未来 SDK 改了结构，tracing 仍能用，只是没有时钟保护。
    """
    otel_span = getattr(observation, "_otel_span", None)
    if otel_span is None:
        return
    try:
        if end:
            otel_span._end_time = _monotonic_wall_ns()
        else:
            otel_span._start_time = _monotonic_wall_ns()
    except Exception:
        logger.debug("langfuse= timestamp_pin_failed", exc_info=True)


def _close(cm, observation=None, exc: Optional[BaseException] = None) -> None:
    try:
        cm.__exit__(type(exc) if exc else None, exc, exc.__traceback__ if exc else None)
    except Exception:
        logger.debug("langfuse= context_close_failed", exc_info=True)
    if observation is not None:
        _stamp(observation, end=True)


@contextmanager
def _observation(kind: str, name: str, **kwargs):
    """打开 span/generation 并关闭，但不掩盖函数体里的异常。"""
    client = _client()
    if client is None:
        yield _NullHandle()
        return
    try:
        cm = client.start_as_current_observation(name=name, as_type=kind, **kwargs)
        observation = cm.__enter__()
        _stamp(observation, end=False)
    except Exception:
        logger.warning("langfuse= observation_open_failed name=%s", name, exc_info=True)
        yield _NullHandle()
        return
    handle = _Handle(observation)
    try:
        yield handle
    except BaseException as exc:
        handle.error(exc)
        _close(cm, observation)
        raise
    else:
        _close(cm, observation)


@contextmanager
def trace(name: str, *, user_id: Optional[str] = None,
          session: Optional[str] = None, input: Any = None,
          metadata: Optional[dict] = None, tags: Optional[list] = None,
          route: Optional[str] = None):
    """根 span，带 trace 级 user/session/tags/environment。"""
    client = _client()
    if client is None:
        yield _NullHandle()
        return
    clean_tags = [tag for tag in (tags or []) if tag]
    if route:
        clean_tags.append(f"route:{route}")
    clean_tags = list(dict.fromkeys(clean_tags))

    @contextmanager
    def _root():
        from langfuse import propagate_attributes

        with propagate_attributes(
            user_id=user_id,
            session_id=session or (session_id(user_id) if user_id else None),
            metadata=metadata,
            tags=clean_tags,
            trace_name=name,
            environment=LANGFUSE_ENVIRONMENT,
        ):
            with client.start_as_current_observation(
                name=name,
                as_type="span",
                input=input,
                metadata=metadata,
            ) as span:
                yield span

    try:
        cm = _root()
        observation = cm.__enter__()
        _stamp(observation, end=False)
    except Exception:
        logger.warning("langfuse= trace_open_failed name=%s", name, exc_info=True)
        yield _NullHandle()
        return
    handle = _Handle(observation)
    try:
        yield handle
    except BaseException as exc:
        handle.error(exc)
        _close(cm, observation)
        raise
    else:
        _close(cm, observation)


@contextmanager
def span(name: str, *, input: Any = None, metadata: Optional[dict] = None,
         as_type: str = "span"):
    """当前 trace 内的子 span（例如 MCP/联网搜索调用）。"""
    with _observation(as_type, name, input=input, metadata=metadata) as handle:
        yield handle


@contextmanager
def generation(name: str, *, model: str, input: Any = None,
               model_parameters: Optional[dict] = None,
               metadata: Optional[dict] = None):
    """LLM generation 子 span；结束后更新 output/usage。"""
    with _observation(
        "generation", name,
        input=input,
        metadata=metadata,
        model=model,
        model_parameters=model_parameters,
    ) as handle:
        yield handle
