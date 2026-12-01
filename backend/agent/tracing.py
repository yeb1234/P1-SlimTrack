"""Langfuse tracing for SlimTrack, with a hard no-op fallback.

Design constraints:

* Observability must never break the product. If the SDK is missing, the keys
  are absent, or the Langfuse server is down, every helper here degrades to a
  no-op context manager instead of raising into the request path.
* The server is Langfuse v4 (events/OTel ingestion). The pinned SDK (5.x) sends
  spans over OTel; the legacy ``/api/public/traces`` endpoint is not available
  in that mode, so verification is done through the UI / v2 observation API.
* Prompts contain health data. Content capture is therefore configurable and
  every exported payload passes through ``mask`` to strip credentials.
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
# This host runs on the local CMOS clock (w32tm has no reliable source), so
# wall time can step during a long LLM call. OTel timestamps then produce
# negative latencies. Anchor span timestamps to a monotonic clock once and map
# elapsed time onto that anchor: durations stay truthful across clock steps.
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
    """True only when tracing is switched on and both keys are present."""
    return bool(_STATUS["enabled"])


def status() -> dict:
    """Secret-free status for /ready and logs."""
    return dict(_STATUS)


def _mask(data: Any) -> Any:
    """Redact credentials before Langfuse exports a payload.

    The SDK calls this as ``mask(data=...)``; the parameter name is part of the
    contract, not cosmetic.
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
    """Create the SDK client once; never raise to the caller."""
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
    except Exception as exc:  # missing package, bad config, bad URL...
        _STATUS["last_error"] = f"{type(exc).__name__}: {exc}"[:300]
        logger.warning("langfuse= status=init_failed error=%s", _STATUS["last_error"])
        _CLIENT = None
    return _CLIENT


def _client():
    return _init_client()


def startup() -> bool:
    """Initialise and verify credentials. Never blocks startup for long."""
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
    """Flush queued spans on process shutdown."""
    client = _CLIENT
    if client is None:
        return
    try:
        client.flush()
        logger.info("langfuse= status=flushed")
    except Exception as exc:
        logger.warning("langfuse= status=flush_failed error=%s", type(exc).__name__)


# ── payload helpers ─────────────────────────────────────────────────────────

def truncate_text(value: Any, limit: Optional[int] = None) -> str:
    """Return a string capped at ``limit`` characters.

    Langfuse keeps the full prompt by default, which is the wrong default for
    health data and for a 14-day report context. Truncation is marked so the UI
    never pretends the captured text is complete.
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
    """Convert LangChain messages into a compact, readable chat transcript."""
    items = list(messages)
    if not items:
        return []
    total = int(limit or LANGFUSE_MAX_TEXT_CHARS)
    # Keep the system prompt readable but leave most of the budget for the
    # actual user turn: system prompts carry the whole profile.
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
    """Build Langfuse usage details without inventing missing numbers."""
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
    """Group a tenant's turns into one Langfuse session."""
    return f"slimtrack:{user_id}"[:200]


# ── no-op handles ───────────────────────────────────────────────────────────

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
    """Wall-clock-shaped timestamp that cannot jump backwards."""
    return _CLOCK_ANCHOR_WALL_NS + (time.perf_counter_ns() - _CLOCK_ANCHOR_MONO_NS)


def _stamp(observation, *, end: bool) -> None:
    """Pin an SDK span's OTel timestamp to the monotonic anchor.

    langfuse 5.2.0 wraps an ``opentelemetry.sdk.trace._Span``; the public OTel
    API has no way to pass an explicit start time, so this touches the two
    private fields the exporter reads. Missing fields are ignored: if a future
    SDK changes shape, tracing still works, only without the clock guard.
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
    """Open a span/generation and close it without masking body exceptions."""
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
    """Root span with trace-level user/session/tags/environment."""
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
    """Child span inside the current trace (e.g. an MCP/web-search call)."""
    with _observation(as_type, name, input=input, metadata=metadata) as handle:
        yield handle


@contextmanager
def generation(name: str, *, model: str, input: Any = None,
               model_parameters: Optional[dict] = None,
               metadata: Optional[dict] = None):
    """LLM generation child span; update it with output/usage when done."""
    with _observation(
        "generation", name,
        input=input,
        metadata=metadata,
        model=model,
        model_parameters=model_parameters,
    ) as handle:
        yield handle
