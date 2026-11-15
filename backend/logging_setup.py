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
import os
import sys
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, MutableMapping

_TZ = timezone.utc

# Populated by RequestLogMiddleware; "-" outside a request (startup, tasks).
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

LOG_FORMAT = os.getenv("LOG_FORMAT", "text").lower()      # text | json
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

_SECRET_KEYS = {
    "password", "passwd", "secret", "token", "access_token", "refresh_token",
    "authorization", "api_key", "apikey", "jwt_secret", "salt", "password_hash",
}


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


class TextFormatter(logging.Formatter):
    """Human-readable, keeps the request id visible at the start of the line."""

    def format(self, record: logging.LogRecord) -> str:
        rid = getattr(record, "rid", None) or request_id_var.get()
        base = f"{self.formatTime(record, '%H:%M:%S')} {record.levelname:<7} [{rid}] {record.getMessage()}"
        extras = {
            k: v for k, v in record.__dict__.items()
            if k in ("method", "path", "status", "duration_ms", "user", "ip",
                     "action", "detail", "bytes")
        }
        if extras:
            base += "  " + " ".join(f"{k}={v}" for k, v in extras.items())
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


class JsonFormatter(logging.Formatter):
    """One JSON object per line — what a collector expects."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, _TZ).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "rid": getattr(record, "rid", None) or request_id_var.get(),
        }
        for key in ("method", "path", "status", "duration_ms", "user", "ip",
                    "action", "detail", "bytes"):
            value = getattr(record, key, None)
            if value is not None:
                entry[key] = value
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def setup_logging() -> None:
    """Configure the root logger once, after uvicorn has done its own setup."""
    formatter = JsonFormatter() if LOG_FORMAT == "json" else TextFormatter()
    handlers: list[logging.Handler] = []

    # Console: what `docker logs` shows. Writes to the raw fd because under
    # uvicorn's process handling sys.stdout may be wrapped, and a handler bound
    # to the wrapper can swallow lines.
    console = logging.StreamHandler(sys.__stdout__ or sys.stdout)
    console.setFormatter(formatter)
    handlers.append(console)

    # File: the reliable path. In the container, console output from a request
    # handler did not reach `docker logs` even though startup lines did, so
    # application logs also go to a rotated file on a mounted volume.
    log_file = os.getenv("LOG_FILE", "").strip()
    if log_file:
        try:
            from logging.handlers import RotatingFileHandler

            os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
            file_handler = RotatingFileHandler(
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
