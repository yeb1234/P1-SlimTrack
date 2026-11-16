"""Per-request logging.

One line per request, carrying a request id that every other log line in that
request inherits (via the ContextVar in logging_setup). The id is echoed in
X-Request-ID so a user can report "request abc123 failed" and the whole story is
one grep away.

Probe endpoints are skipped: /health and /ready are called every few seconds
and would otherwise be 95% of the log.

Identity: the `user=` field is the JWT `sub` read from the Authorization
header. The token is NOT verified here — this is log attribution only, the
route still authenticates independently. The raw token is never written to
the log; requests without a bearer token are recorded as `-`.
"""

import base64
import json
import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware

from .logging_setup import ensure_logging, request_id_var
from .security import client_ip

log = logging.getLogger("slimtrack.request")

# Not logged: liveness probes and metrics scrapes would drown real traffic.
SKIP_PATHS = ("/health", "/ready", "/metrics", "/favicon.ico")


def _bearer_sub(request) -> str:
    """Read `sub` out of a Bearer JWT without verifying the signature.

    Returns `-` when there is no bearer token, a malformed token, or no sub
    claim. The token string itself is never returned or logged.
    """
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return "-"
    token = auth[7:].strip()
    parts = token.split(".")
    if len(parts) < 2:
        return "-"
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        sub = payload.get("sub")
        return str(sub)[:64] if sub else "-"
    except Exception:
        return "-"


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.url.path
        if path in SKIP_PATHS:
            return await call_next(request)

        # Honour an upstream id (gateway, load balancer) so traces join up;
        # cap the length to keep a hostile header from inflating every line.
        rid = (request.headers.get("x-request-id") or uuid.uuid4().hex[:12])[:64]
        token = request_id_var.set(rid)
        started = time.perf_counter()
        user = _bearer_sub(request)

        try:
            response = await call_next(request)
        except Exception:
            # Without this, a 500 produced no log line at all: docker logs showed
            # startup and nothing else, so the failure had to be reproduced
            # locally to see the stack.
            elapsed = (time.perf_counter() - started) * 1000
            log.exception(
                "%s %s -> 500 (%.1fms) ip=%s",
                request.method, path, elapsed, client_ip(request),
                extra={"rid": rid, "user": user},
            )
            request_id_var.reset(token)
            raise

        elapsed = (time.perf_counter() - started) * 1000
        status = response.status_code
        ensure_logging()

        # Keep extra minimal: only the fields the formatter knows about, so a
        # LogRecord key collision cannot silently swallow the line.
        logging.getLogger("slimtrack.request").log(
            logging.WARNING if status >= 400 else logging.INFO,
            "%s %s -> %s (%.1fms) ip=%s",
            request.method, path, status, elapsed, client_ip(request),
            extra={"rid": rid, "method": request.method, "path": path,
                   "status": status, "duration_ms": round(elapsed, 1), "user": user},
        )
        response.headers["X-Request-ID"] = rid
        request_id_var.reset(token)
        return response
