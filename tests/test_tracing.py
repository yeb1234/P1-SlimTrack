"""Tracing contract tests.

Run standalone (``python tests/test_tracing.py``) or through pytest. No
network or real Langfuse server is used: a fake client and a fake ``langfuse``
module pin the SDK-facing contract, while the live instance is verified by
``tests/probe_langfuse.py``.

The suite covers every public tracing entry point plus the failure paths that
must never leak into the request path:

* disabled / no-op fallback and business-exception propagation
* mask / truncation / message snapshots / usage mapping
* handle update/error, including HTTP status and secret redaction
* span/generation open, close, exception and open-failure paths
* root trace attributes (user, session, tags, route, environment)
* startup auth check and shutdown flush
* monotonic timestamp pinning

It intentionally avoids asserting Langfuse's internal ClickHouse schema; that
is the live probe's job.
"""

from __future__ import annotations

import contextlib
import os
import sys
import types
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend import tracing


class _Message:
    def __init__(self, role, content):
        self.type = role
        self.content = content


class _FakeOtelSpan:
    def __init__(self):
        self._start_time = None
        self._end_time = None


class _FakeObservation:
    def __init__(self):
        self._otel_span = _FakeOtelSpan()
        self.updates = []
        self.update_error = None

    def update(self, **kwargs):
        if self.update_error:
            raise self.update_error
        self.updates.append(kwargs)


class _FakeCM:
    def __init__(self, observation, exit_error=None):
        self.observation = observation
        self.exit_error = exit_error
        self.exit_args = None

    def __enter__(self):
        return self.observation

    def __exit__(self, exc_type, exc, tb):
        self.exit_args = (exc_type, exc, tb)
        if self.exit_error:
            raise self.exit_error
        return False


class _FakeClient:
    def __init__(self):
        self.calls = []
        self.observation = _FakeObservation()
        self.start_error = None
        self.exit_error = None
        self.auth_ok = True
        self.auth_error = None
        self.flushed = False
        self.flush_error = None

    def start_as_current_observation(self, **kwargs):
        self.calls.append(kwargs)
        if self.start_error:
            raise self.start_error
        return _FakeCM(self.observation, exit_error=self.exit_error)

    def auth_check(self):
        if self.auth_error:
            raise self.auth_error
        return self.auth_ok

    def flush(self):
        self.flushed = True
        if self.flush_error:
            raise self.flush_error


@contextlib.contextmanager
def _client_patch(client):
    with patch.object(tracing, "_CLIENT", client):
        with patch.object(tracing, "_INIT_TRIED", True):
            with patch.dict(
                tracing._STATUS,
                {
                    "enabled": True,
                    "initialized": True,
                    "auth_ok": True,
                    "last_error": "",
                },
            ):
                yield


@contextlib.contextmanager
def _disabled_patch():
    with patch.object(tracing, "_CLIENT", None):
        with patch.object(tracing, "_INIT_TRIED", True):
            with patch.dict(tracing._STATUS, {"enabled": False}):
                yield


@contextlib.contextmanager
def _fake_langfuse(captured):
    module = types.ModuleType("langfuse")

    @contextlib.contextmanager
    def propagate_attributes(**kwargs):
        captured.update(kwargs)
        yield

    module.propagate_attributes = propagate_attributes
    with patch.dict(sys.modules, {"langfuse": module}):
        yield


def _expect_raises(exc_type, fn):
    try:
        fn()
    except exc_type:
        return
    raise AssertionError(f"expected {exc_type.__name__}")


# ── no-op / mask / formatting ──────────────────────────────────────────────


def test_trace_is_noop_when_disabled():
    with _disabled_patch():
        with tracing.trace("x", user_id="u", input={"a": 1}) as span:
            span.update(output={"ok": True})
            with tracing.generation("g", model="m") as gen:
                gen.update(output="hi", usage_details=tracing.usage_details(1, 1))


def test_business_exception_propagates_when_disabled():
    def run():
        with _disabled_patch():
            with tracing.trace("x", user_id="u"):
                raise RuntimeError("boom")

    _expect_raises(RuntimeError, run)


def test_mask_redacts_secret_keys_and_tokens():
    masked = tracing._mask({
        "API_KEY": "sk-lf-1234567890abcdef",
        "nested": {"password": "p", "note": "Bearer abcdefghijkl"},
        "items": [{"access_token": "token-value"}],
        "text": "key sk-lf-89ccd3c8-86b2-4871-993d-2fa48e822e68 here",
    })
    assert masked["API_KEY"] == "***"
    assert masked["nested"]["password"] == "***"
    assert masked["nested"]["note"] == "***"
    assert masked["items"][0]["access_token"] == "***"
    assert "sk-lf-" not in masked["text"]
    assert "Bearer" not in masked["nested"]["note"]


def test_truncate_text_respects_capture_and_limit():
    with patch.object(tracing, "LANGFUSE_CAPTURE_CONTENT", False):
        assert tracing.truncate_text("anything") == "[content capture disabled]"

    with patch.object(tracing, "LANGFUSE_CAPTURE_CONTENT", True):
        result = tracing.truncate_text("x" * 50, limit=10)
        assert result.startswith("x" * 10 + "…[truncated 40 chars]")
        assert tracing.truncate_text({"a": 1}, limit=100) == '{"a": 1}'


def test_message_snapshot_maps_roles_and_truncates():
    assert tracing.message_snapshot([], limit=100) == []

    snapshot = tracing.message_snapshot([
        _Message("system", "system"),
        _Message("human", "x" * 500),
        _Message("ai", {"answer": "ok"}),
    ], limit=600)
    assert [item["role"] for item in snapshot] == ["system", "user", "assistant"]
    assert "truncated" in snapshot[1]["content"]
    assert '"answer": "ok"' in snapshot[2]["content"]


def test_usage_details_never_invents_numbers():
    assert tracing.usage_details(10, 4) == {"input": 10, "output": 4, "total": 14}
    assert tracing.usage_details("unknown", 4) is None
    assert tracing.usage_details(None, None) is None
    # bool is an int subclass; token counters should not accept it.
    assert tracing.usage_details(True, 4) is None


def test_status_and_session_are_stable_and_secret_free():
    status = tracing.status()
    assert "enabled" in status
    assert "pk-" not in str(status) and "sk-" not in str(status)
    assert tracing.session_id("tenant-a") == tracing.session_id("tenant-a")
    assert tracing.session_id("tenant-a") != tracing.session_id("tenant-b")


# ── handles ────────────────────────────────────────────────────────────────


def test_null_handle_is_safe():
    handle = tracing._NullHandle()
    handle.update(output="x")
    handle.error(RuntimeError("boom"))


def test_handle_filters_none_and_swallows_update_errors():
    observation = _FakeObservation()
    handle = tracing._Handle(observation)
    handle.update(output=None, level="WARNING")
    assert observation.updates == [{"level": "WARNING"}]

    observation.update_error = RuntimeError("sdk broke")
    handle.update(output="ignored")  # must not raise


def test_handle_error_adds_http_status_and_masks_secret():
    observation = _FakeObservation()
    handle = tracing._Handle(observation)

    class ProviderError(Exception):
        status_code = 429

    handle.error(ProviderError("quota exhausted sk-lf-1234567890abcdef"))
    update = observation.updates[-1]
    assert update["level"] == "ERROR"
    assert "HTTP 429" in update["status_message"]
    assert "sk-lf-" not in update["status_message"]


def test_handle_error_reads_response_status():
    observation = _FakeObservation()
    handle = tracing._Handle(observation)

    class WrappedError(Exception):
        response = types.SimpleNamespace(status_code=503)

    handle.error(WrappedError("upstream down"))
    assert "HTTP 503" in observation.updates[-1]["status_message"]


def test_stamp_pins_start_and_end_times():
    observation = _FakeObservation()
    tracing._stamp(observation, end=False)
    assert isinstance(observation._otel_span._start_time, int)
    tracing._stamp(observation, end=True)
    assert isinstance(observation._otel_span._end_time, int)

    # A future SDK without the private OTel span must be a no-op.
    tracing._stamp(object(), end=False)


# ── span / generation ──────────────────────────────────────────────────────


def test_span_success_updates_and_closes():
    client = _FakeClient()
    with _client_patch(client):
        with tracing.span("tool.web_search", input={"q": "x"},
                          metadata={"provider": "bailian"}) as handle:
            handle.update(output={"count": 1})

    call = client.calls[0]
    assert call["name"] == "tool.web_search"
    assert call["as_type"] == "span"
    assert call["input"] == {"q": "x"}
    assert call["metadata"] == {"provider": "bailian"}
    assert client.observation.updates[-1] == {"output": {"count": 1}}
    assert isinstance(client.observation._otel_span._start_time, int)
    assert isinstance(client.observation._otel_span._end_time, int)


def test_generation_passes_model_parameters():
    client = _FakeClient()
    with _client_patch(client):
        with tracing.generation(
            "llm.chat", model="deepseek-flash",
            input=[{"role": "user", "content": "hi"}],
            model_parameters={"temperature": 0.2},
        ):
            pass

    call = client.calls[0]
    assert call["as_type"] == "generation"
    assert call["model"] == "deepseek-flash"
    assert call["model_parameters"] == {"temperature": 0.2}


def test_span_exception_is_marked_and_reraised():
    client = _FakeClient()
    with _client_patch(client):
        def run():
            with tracing.span("tool.web_search"):
                raise RuntimeError("search failed")

        _expect_raises(RuntimeError, run)

    assert client.observation.updates[-1]["level"] == "ERROR"
    assert "search failed" in client.observation.updates[-1]["status_message"]
    assert client.observation._otel_span._end_time is not None


def test_observation_open_failure_returns_noop():
    client = _FakeClient()
    client.start_error = RuntimeError("sdk unavailable")
    with _client_patch(client):
        with tracing.span("tool.web_search") as handle:
            handle.update(output="ignored")  # must not raise


def test_close_failure_is_swallowed():
    client = _FakeClient()
    client.exit_error = RuntimeError("close failed")
    with _client_patch(client):
        with tracing.span("tool.web_search"):
            pass  # close error must not escape


# ── root trace ─────────────────────────────────────────────────────────────


def test_trace_sets_user_session_tags_route_and_environment():
    client = _FakeClient()
    captured = {}
    with _client_patch(client):
        with _fake_langfuse(captured):
            with tracing.trace(
                "chat.turn", user_id="u1", input={"message": "hi"},
                metadata={"tenant": "u1"}, tags=["app:slimtrack", "app:slimtrack", ""],
                route="chat",
            ) as handle:
                handle.update(output={"reply": "ok"})

    assert captured["user_id"] == "u1"
    assert captured["session_id"] == "slimtrack:u1"
    assert captured["tags"] == ["app:slimtrack", "route:chat"]
    assert captured["trace_name"] == "chat.turn"
    assert captured["environment"] == tracing.LANGFUSE_ENVIRONMENT
    assert client.calls[0]["as_type"] == "span"
    assert client.calls[0]["name"] == "chat.turn"
    assert client.observation.updates[-1] == {"output": {"reply": "ok"}}


def test_trace_uses_explicit_session():
    client = _FakeClient()
    captured = {}
    with _client_patch(client):
        with _fake_langfuse(captured):
            with tracing.trace("report.generate", user_id="u1", session="custom-session"):
                pass
    assert captured["session_id"] == "custom-session"


def test_trace_exception_is_marked_and_reraised():
    client = _FakeClient()
    captured = {}
    with _client_patch(client):
        with _fake_langfuse(captured):
            def run():
                with tracing.trace("chat.turn", user_id="u1"):
                    raise RuntimeError("provider down")

            _expect_raises(RuntimeError, run)

    assert client.observation.updates[-1]["level"] == "ERROR"
    assert "provider down" in client.observation.updates[-1]["status_message"]


def test_trace_open_failure_returns_noop():
    client = _FakeClient()
    client.start_error = RuntimeError("sdk unavailable")
    captured = {}
    with _client_patch(client):
        with _fake_langfuse(captured):
            with tracing.trace("chat.turn", user_id="u1") as handle:
                handle.update(output="ignored")  # must not raise


# ── lifecycle ──────────────────────────────────────────────────────────────


def test_startup_auth_check_success_and_failure():
    client = _FakeClient()
    client.auth_ok = True
    with _client_patch(client):
        assert tracing.startup() is True
        assert tracing.status()["auth_ok"] is True

    client.auth_ok = False
    with _client_patch(client):
        assert tracing.startup() is False
        assert tracing.status()["auth_ok"] is False

    client.auth_error = RuntimeError("auth endpoint down")
    with _client_patch(client):
        assert tracing.startup() is False
        assert "auth endpoint down" in tracing.status()["last_error"]


def test_shutdown_flushes_and_swallows_errors():
    client = _FakeClient()
    with _client_patch(client):
        tracing.shutdown()
        assert client.flushed is True

    client = _FakeClient()
    client.flush_error = RuntimeError("flush failed")
    with _client_patch(client):
        tracing.shutdown()  # must not raise


def main():
    tests = [
        (name, fn) for name, fn in sorted(globals().items())
        if name.startswith("test_") and callable(fn)
    ]
    failures = []
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as exc:  # noqa: BLE001 - test harness
            failures.append((name, exc))
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - len(failures)} passed / {len(failures)} failed "
          f"({len(tests)} total)")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
