"""Request logging behaviour.

The bug this guards against is not "logs look ugly" but "logs are absent": the
app served requests with slimtrack.request.disabled == True because uvicorn's
dictConfig(disable_existing_loggers=True) ran after import. Nothing in the log
said so. These checks assert a line is actually emitted.
"""
import logging
import os
import sys

sys.path.insert(0, ".")

from fastapi.testclient import TestClient  # noqa: E402

from backend.logging_setup import redact, setup_logging  # noqa: E402

os.environ.setdefault("DATABASE_URL", "postgresql://slimtrack_app:slimtrack_app_pw@127.0.0.1:5433/slimtrack")
os.environ.setdefault("DATABASE_ADMIN_URL", "postgresql://slimtrack:slimtrack@127.0.0.1:5433/slimtrack")

FAILED = []
_records: list[logging.LogRecord] = []


class _Capture(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        _records.append(record)


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def _client() -> TestClient:
    from backend.main import app
    setup_logging()
    logger = logging.getLogger("slimtrack.request")
    logger.addHandler(_Capture())
    logger.setLevel(logging.INFO)
    return TestClient(app, raise_server_exceptions=False)


def test_request_line():
    global _records
    _records = []
    client = _client()
    r = client.get("/api/v1/users/demo_glp1/snapshot")
    lines = [x for x in _records if x.getMessage().startswith("GET /api/v1")]
    check("请求产生一条日志", len(lines) >= 1, len(_records))
    if lines:
        rec = lines[-1]
        check("日志级别为 INFO（2xx）", rec.levelno == logging.INFO, rec.levelno)
        check("携带 request_id", bool(getattr(rec, "rid", "")), getattr(rec, "rid", None))
        check("携带耗时", getattr(rec, "duration_ms", None) is not None,
              getattr(rec, "duration_ms", None))
    check("响应头回传 X-Request-ID", bool(r.headers.get("x-request-id")),
          r.headers.get("x-request-id"))


def test_4xx_is_warning():
    global _records
    _records = []
    client = _client()
    client.get("/definitely-not-a-route")
    warn = [x for x in _records if x.levelno == logging.WARNING]
    check("4xx 记为 WARNING", len(warn) >= 1, [(x.levelno, x.getMessage()) for x in _records])


def test_500_logs_traceback():
    global _records
    _records = []
    client = _client()

    # A throwaway route is more reliable than monkeypatching a dependency: the
    # route raises inside the request, so the exception has to travel through the
    # middleware stack exactly as a real failure would.
    from backend.main import app

    def _boom():
        raise RuntimeError("synthetic failure for the logging test")

    path = "/__logging_probe_500"
    app.add_api_route(path, _boom, methods=["GET"])
    try:
        client.get(path)
    finally:
        app.router.routes = [r for r in app.router.routes
                             if getattr(r, "path", "") != path]

    errors = [x for x in _records if x.levelno >= logging.ERROR]
    check("500 记为 ERROR", len(errors) >= 1, len(_records))
    with_tb = [x for x in errors if x.exc_info]
    check("500 带堆栈", len(with_tb) >= 1, [x.getMessage() for x in errors])


def test_probe_not_logged():
    global _records
    _records = []
    client = _client()
    client.get("/health")
    health_lines = [x for x in _records if "/health" in x.getMessage()]
    check("健康检查不刷日志", len(health_lines) == 0, len(health_lines))


def test_redaction():
    masked = redact({"password": "hunter2", "username": "a", "nested": {"token": "t"}})
    check("密码被遮蔽", masked["password"] == "***", masked["password"])
    check("普通字段保留", masked["username"] == "a", masked["username"])
    check("嵌套 token 被遮蔽", masked["nested"]["token"] == "***", masked["nested"])


def test_logger_not_left_disabled():
    from backend.logging_setup import ensure_logging

    logging.getLogger("slimtrack.request").disabled = True
    ensure_logging()
    check("自愈恢复被禁用的 logger", logging.getLogger("slimtrack.request").disabled is False)


if __name__ == "__main__":
    test_redaction()
    test_logger_not_left_disabled()
    test_request_line()
    test_4xx_is_warning()
    test_500_logs_traceback()
    test_probe_not_logged()
    print("\n%s" % ("ALL LOGGING CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
