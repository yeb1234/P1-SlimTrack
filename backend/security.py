"""Security middleware — interview-demo grade hardening.

- Rate limiting (in-memory, per client IP) to blunt brute-force / abuse.
- Security response headers (X-Content-Type-Options, X-Frame-Options, HSTS, etc.).
- Lightweight structured audit logging for auth & tenant actions.
- CORS is intentionally tightened at the gateway (Nginx / CLB) in production.

Note: in-memory rate limiting is per-process. For multi-replica production,
swap the store for Redis — documented in DEPLOY_TENCENT_CLOUD.md. This is a
deliberate, explainable trade-off for a single-node demo.
"""

import logging
import time
from collections import defaultdict, deque
from typing import Deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
audit_log = logging.getLogger("slimtrack.audit")


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window rate limiter keyed by client IP.

    Exempts /health and static assets. Auth endpoints get a stricter limit.
    """

    def __init__(self, app, max_requests: int = 120, window_seconds: int = 60,
                 auth_max: int = 10):
        super().__init__(app)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.auth_max = auth_max
        self._hits: dict[str, Deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        # Exempt health checks, favicon and static/frontend assets.
        if path in ("/health", "/favicon.ico", "/") or not path.startswith("/api/"):
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        is_auth = path.startswith("/api/v2/auth")
        limit = self.auth_max if is_auth else self.max_requests
        key = f"{client_ip}:{'auth' if is_auth else 'api'}"

        now = time.time()
        bucket = self._hits[key]
        while bucket and bucket[0] <= now - self.window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            audit_log.warning("rate_limit_exceeded ip=%s path=%s", client_ip, path)
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests"},
                headers={"Retry-After": str(self.window_seconds)},
            )
        bucket.append(now)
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
        # HSTS only meaningful over HTTPS; gateway also sets this.
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
        return response


def audit(action: str, user_id: str = "-", **extra) -> None:
    """Emit a structured audit line."""
    kv = " ".join(f"{k}={v}" for k, v in extra.items())
    audit_log.info("action=%s user_id=%s %s", action, user_id, kv)
