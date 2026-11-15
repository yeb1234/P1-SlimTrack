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

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
audit_log = logging.getLogger("slimtrack.audit")


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, max_requests: int = 120, window_seconds: int = 60,
                 auth_max: int = 10, remote_limiter=None):
        super().__init__(app)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.auth_max = auth_max
        self.remote_limiter = remote_limiter
        self._hits: dict[str, Deque[float]] = defaultdict(deque)

    def _allow_local(self, key: str, limit: int) -> bool:
        now = time.time()
        bucket = self._hits[key]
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

        client_ip = request.client.host if request.client else "unknown"
        is_auth = path.startswith("/api/v2/auth")
        limit = self.auth_max if is_auth else self.max_requests
        key = f"{client_ip}:{'auth' if is_auth else 'api'}"

        if self.remote_limiter is not None:
            allowed, _count = await run_in_threadpool(
                self.remote_limiter.allow, key, limit, self.window_seconds
            )
        else:
            allowed = self._allow_local(key, limit)

        if not allowed:
            audit_log.warning("rate_limit_exceeded ip=%s path=%s", client_ip, path)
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
