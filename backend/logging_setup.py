"""Structured logging and per-request context.

Before this, `docker logs` contained startup lines and nothing else: no request
logs, no tracebacks. Diagnosing a 500 meant reproducing it locally, and there
was no way to answer "who called this, how long did it take, what failed".

Design choices:

- **One line per request**, JSON-optional. A small install does not need a log
  pipeline; it needs to be able to `docker logs | grep <request-id>` and see the
  whole story of one call.
- **request_id in a ContextVar**, not passed through call signatures. Every log
  line emitted while handling a request carries it automatically.
- **Skip probe endpoints.** /health, /ready and /metrics are hit every few
  seconds by monitoring; logging them would drown everything else.
- **Redaction is explicit, not automatic.** Fields named like secrets are
  scrubbed; everything else is logged as-is, because blanket redaction tends to
  remove the thing you needed.
"""

import json
import logging
from logging import handlers
import os
import re
import sys
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, MutableMapping

# Populated by RequestLogMiddleware; "-" outside a request (startup, tasks).
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

LOG_FORMAT = os.getenv("LOG_FORMAT", "text").lower()      # text | json
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()


def _parse_tz_offset(offset: str) -> timezone:
    """Parse an ISO-style offset (`+08:00`, `-05:30`, `+0800`) into a tzinfo.

    Falls back to UTC+8 (business timezone) on anything unparseable, so a bad
    env value never takes down logging.
    """
    match = re.match(r"^\s*([+-])(\d{2}):?(\d{2})\s*$", offset or "")
    if not match:
        return timezone(timedelta(hours=8))
    sign = 1 if match.group(1) == "+" else -1
    hours, minutes = int(match.group(2)), int(match.group(3))
    if hours > 23 or minutes > 59:
        return timezone(timedelta(hours=8))
    return timezone(timedelta(hours=sign * hours, minutes=sign * minutes))


# Business timezone: the container clock is UTC, but users read logs in UTC+8.
# Overridable per deployment, e.g. TZ_OFFSET=+09:00.
BUSINESS_TZ = _parse_tz_offset(os.getenv("TZ_OFFSET", "+08:00"))

_SECRET_KEYS = {
    "password", "passwd", "secret", "token", "access_token", "refresh_token",
    "authorization", "api_key", "apikey", "jwt_secret", "salt", "password_hash",
}

# Extra attributes the formatters are allowed to render. Keeping the list
# explicit stops a stray LogRecord key from silently swallowing a line.
_EXTRA_FIELDS = (
    "method", "path", "status", "duration_ms", "user", "ip",
    "action", "detail", "bytes",
    # MCP tool call lines (mcp_tool=)
    "tool", "user_id", "arg_summary", "error",
    # LLM call lines (llm_call=)
    "model", "prompt_tokens", "completion_tokens", "kind",
)


def redact(payload: dict) -> dict:
    """Mask values whose key looks like a credential."""
    out = {}
    for key, value in payload.items():
        if key.lower() in _SECRET_KEYS:
            out[key] = "***"
        elif isinstance(value, dict):
            out[key] = redact(value)
        else:
            out[key] = value
    return out


def _stamp(record: logging.LogRecord) -> str:
    """Localised timestamp with an explicit offset, e.g. `2026-11-16 18:52:05+08:00`."""
    return datetime.fromtimestamp(record.created, BUSINESS_TZ).isoformat(
        timespec="seconds"
    ).replace("T", " ")


class TextFormatter(logging.Formatter):
    """Human-readable, keeps the request id visible at the start of the line."""

    def format(self, record: logging.LogRecord) -> str:
        rid = getattr(record, "rid", None) or request_id_var.get()
        message = record.getMessage()
        base = f"{_stamp(record)} {record.levelname:<7} [{rid}] {message}"
        # The message text often already spells the fields out (`ip=...`,
        # `mcp_tool= name=... status=ok duration_ms=...`). Appending every extra
        # again produced lines with the same key twice, e.g.
        #   mcp_tool= ... duration_ms=40.1  ... duration_ms=40.1
        # Only append a field the message does not already carry. The prefix
        # guard keeps `tool=` from matching inside `mcp_tool=`.
        extras = {}
        for k in _EXTRA_FIELDS:
            value = getattr(record, k, None)
            if value is None:
                continue
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(k)}=", message):
                continue
            extras[k] = value
        if extras:
            base += "  " + " ".join(f"{k}={v}" for k, v in extras.items())
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


class JsonFormatter(logging.Formatter):
    """One JSON object per line — what a collector expects."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, BUSINESS_TZ).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "rid": getattr(record, "rid", None) or request_id_var.get(),
        }
        for key in _EXTRA_FIELDS:
            value = getattr(record, key, None)
            if value is not None:
                entry[key] = value
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


# ---------- process-safe rotating file handler ----------

try:
    import fcntl  # POSIX only; the app container is Linux.
    _HAS_FCNTL = True
except ImportError:  # Windows dev hosts without the POSIX module.
    _HAS_FCNTL = False


class ProcessSafeRotatingFileHandler(handlers.RotatingFileHandler):
    """RotatingFileHandler that serialises emit + rollover with an exclusive lock.

    The stock RotatingFileHandler is not multiprocess-safe: with WEB_CONCURRENCY>1
    several workers append to the same file. Two processes can both decide to roll
    over at the same size, rename/truncate each other's archives, and concurrent
    appends can interleave mid-line. A lock file next to the log file holds an
    exclusive flock across the whole emit critical section, so rollover and
    writes stay atomic per process.

    No new third-party dependency: fcntl is stdlib on Linux. On platforms
    without fcntl the lock is a no-op and behaviour matches the stock handler.
    """

    def __init__(self, filename, *args, **kwargs):
        super().__init__(filename, *args, **kwargs)
        self._lock_path = f"{filename}.lock"
        self._lock_fd = None
        if _HAS_FCNTL:
            try:
                self._lock_fd = os.open(self._lock_path, os.O_CREAT | os.O_RDWR, 0o644)
            except OSError:
                # Never let a missing lock file block logging/startup.
                self._lock_fd = None

    def _acquire(self) -> None:
        if self._lock_fd is not None:
            fcntl.flock(self._lock_fd, fcntl.LOCK_EX)

    def _release(self) -> None:
        if self._lock_fd is not None:
            fcntl.flock(self._lock_fd, fcntl.LOCK_UN)

    def emit(self, record: logging.LogRecord) -> None:
        self._acquire()
        try:
            # shouldRollover + do_rollover + the actual write all happen inside
            # this locked section.
            super().emit(record)
        finally:
            self._release()

    def close(self) -> None:
        super().close()
        if self._lock_fd is not None:
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = None


def setup_logging(console: str = "stdout") -> None:
    """Configure the root logger once, after uvicorn has done its own setup.

    `console="stdout"` keeps the HTTP/uvicorn behaviour (docker logs on stdout).
    `console="stderr"` is for standalone MCP stdio processes: the JSON-RPC
    protocol stream rides stdout, so no log handler may write there.
    """
    formatter = JsonFormatter() if LOG_FORMAT == "json" else TextFormatter()
    handlers: list[logging.Handler] = []

    # Console: what `docker logs` shows. Writes to the raw fd because under
    # uvicorn's process handling sys.stdout may be wrapped, and a handler bound
    # to the wrapper can swallow lines.
    stream = sys.stderr if console == "stderr" else (sys.__stdout__ or sys.stdout)
    console = logging.StreamHandler(stream)
    console.setFormatter(formatter)
    handlers.append(console)

    # File: the reliable path. In the container, console output from a request
    # handler did not reach `docker logs` even though startup lines did, so
    # application logs also go to a rotated file on a mounted volume.
    log_file = os.getenv("LOG_FILE", "").strip()
    if log_file:
        try:
            os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
            file_handler = ProcessSafeRotatingFileHandler(
                log_file, maxBytes=10 * 1024 * 1024, backupCount=3, encoding="utf-8"
            )
            file_handler.setFormatter(formatter)
            handlers.append(file_handler)
        except Exception as exc:      # never block startup on logging
            print(f"[logging] file handler unavailable: {exc}", file=sys.stderr)

    root = logging.getLogger()
    # Replace rather than append: uvicorn's default handlers would otherwise
    # print the same record twice in two different formats.
    root.handlers = handlers
    root.setLevel(LOG_LEVEL)
    # Marker so a later standalone-MCP setup call can tell "app HTTP process
    # already owns logging" apart from FastMCP's basicConfig noise.
    root._slimtrack_configured = True

    # uvicorn configures logging with dictConfig(disable_existing_loggers=True),
    # which disables every logger that already existed at import time — including
    # our own module-level loggers. They stay disabled and silently drop records
    # (verified: slimtrack.request.disabled == True while requests were served).
    for name in list(logging.root.manager.loggerDict):
        if name == "uvicorn.access":
            continue
        logging.getLogger(name).disabled = False
    # Our request log already carries the request id and duration; uvicorn's
    # access line would be a second, poorer copy of the same event.
    logging.getLogger("uvicorn.access").disabled = True

    # uvicorn's own loggers keep their handlers but must not double-print.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True

    # SQLAlchemy is chatty at INFO and says nothing useful at that level here.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

    # httpx/httpcore emit a raw "HTTP Request: POST ... 200 OK" INFO line per
    # outbound call. Those lines are not an LLM/tool audit record; keep failures
    # (WARNING+) but suppress the noisy request lines so the structured
    # llm_call= / mcp_tool= entries are what gets grepped.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def setup_mcp_logging() -> None:
    """Logging for a standalone MCP (stdio) process.

    Protocol frames ride stdout, so every handler here targets stderr (plus the
    optional rotated file from LOG_FILE). FastMCP's constructor runs
    `logging.basicConfig` itself; when that is the only thing attached we
    replace it rather than inherit its handler/level. If the FastAPI/HTTP app
    already owned logging (the embedded case), leave that setup untouched.
    """
    root = logging.getLogger()
    if getattr(root, "_slimtrack_configured", False):
        return
    setup_logging(console="stderr")


def ensure_logging() -> None:
    """Repair the logging config if something reset it.

    uvicorn may apply its own dictConfig *after* the application's setup, which
    both reverts the root level and re-disables existing loggers. Checking per
    request costs a few attribute reads and survives that ordering.
    """
    root = logging.getLogger()
    access = logging.getLogger("uvicorn.access")
    if (root.level == logging.getLevelName(LOG_LEVEL)
            and not logging.getLogger("slimtrack.request").disabled
            and access.disabled):
        return
    setup_logging()


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
