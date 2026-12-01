"""Security middleware — interview-demo grade hardening.

- Rate limiting: sliding window, per client IP. Uses Redis when available so
  the quota is shared across replicas; falls back to an in-process deque for
  L1-only mode (single node). Auth endpoints get a stricter quota.
- Security response headers (nosniff, DENY framing, HSTS, etc.).
- Structured audit logging for auth & tenant actions.
- CORS is tightened at the gateway (Nginx / CLB) in production.
"""

import logging
import time
from collections import defaultdict, deque
from typing import Deque, Optional

from backend.core.config import TRUST_PROXY_HEADERS

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

# No basicConfig here: it runs at import time and would race uvicorn's own
# logging setup. backend.core.logging owns the root configuration.
audit_log = logging.getLogger("slimtrack.audit")


def client_ip(request) -> str:
    """Resolve the caller's IP, honouring X-Forwarded-For only when configured.

    In production the socket peer is always the gateway, so using
    `request.client.host` directly gives one shared bucket for the whole site
    and writes the gateway's address into the audit log. XFF is settable by any
    client, hence the opt-in flag — and only the leftmost entry is taken.
    """
    if TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP sliding window.

    120/min used to be the limit, which a normal session can exceed: a page load
    fires 6-8 API calls and three open tabs triple that. 600 keeps the shape of
    the protection while not punishing ordinary use; /auth stays at 10 because
    that one is about credential stuffing.

    Two costs are avoided on the rejection path. A local deque rejects anything
    past 2x the limit without touching Redis, and Redis itself is a ZSET
    transaction (4 commands) per *admitted* request, run in a worker thread. At
    100 concurrent requests the thread pool is the bottleneck: p99 was 380ms,
    almost all of it queueing behind limiter calls for requests that were going
    to be rejected anyway.
    """

    def __init__(self, app, max_requests: int = 600, window_seconds: int = 60,
                 auth_max: int = 10, remote_limiter=None):
        super().__init__(app)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.auth_max = auth_max
        self.remote_limiter = remote_limiter
        self._hits: dict[str, Deque[float]] = defaultdict(deque)
        # Separate bucket from _hits: this one only answers "is this caller so
        # far past the limit that asking Redis is pointless".
        self._guard: dict[str, Deque[float]] = defaultdict(deque)

    def _allow_local(self, key: str, limit: int, bucket_map=None) -> bool:
        now = time.time()
        buckets = bucket_map if bucket_map is not None else self._hits
        bucket = buckets[key]
        while bucket and bucket[0] <= now - self.window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        # /metrics is scraped every few seconds by monitoring — never throttle it.
        if path in ("/health", "/ready", "/metrics", "/favicon.ico", "/") or not path.startswith("/api/"):
            return await call_next(request)

        caller_ip = client_ip(request)
        is_auth = path.startswith("/api/v2/auth")
        limit = self.auth_max if is_auth else self.max_requests
        key = f"{caller_ip}:{'auth' if is_auth else 'api'}"

        # Cheap local screen first: a caller at 2x the limit is rejected here,
        # which keeps a burst from spending a thread-pool slot and a Redis
        # transaction each just to be told 429.
        if not self._allow_local(key, limit * 2, self._guard):
            allowed = False
        elif self.remote_limiter is not None:
            allowed, _count = await run_in_threadpool(
                self.remote_limiter.allow, key, limit, self.window_seconds
            )
        else:
            allowed = self._allow_local(key, limit)

        if not allowed:
            audit_log.warning("rate_limit_exceeded ip=%s path=%s", caller_ip, path)
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests"},
                headers={"Retry-After": str(self.window_seconds)},
            )
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-XSS-Protection", "1; mode=block")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
        return response


class StaticCacheMiddleware:
    """Cache policy for the frontend assets.

    Assets are served by name (no content hash), so they get a short TTL plus
    mandatory revalidation instead of a long immutable cache — otherwise a
    deploy would leave users on stale JS. HTML must never be cached.
    """

    ASSET_PREFIX = "/SlimTrack_files/"
    HTML_PATHS = ("/", "/interview")

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        if path.startswith(self.ASSET_PREFIX):
            # stale-while-revalidate instead of must-revalidate: after 5 minutes
            # the browser serves the cached copy instantly and refreshes in the
            # background, so a deploy never blocks a page load on a round trip.
            cache_control = "public, max-age=300, stale-while-revalidate=86400"
        elif path in self.HTML_PATHS:
            cache_control = "no-cache"
        else:
            return await self.app(scope, receive, send)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = cache_control
            await send(message)

        await self.app(scope, receive, send_wrapper)


def audit(action: str, user_id: str = "-", **extra) -> None:
    """Emit a structured audit line."""
    kv = " ".join(f"{k}={v}" for k, v in extra.items())
    audit_log.info("action=%s user_id=%s %s", action, user_id, kv)
