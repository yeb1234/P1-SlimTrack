"""安全中间件：按面试演示标准做的基础加固。

- 限流：滑动窗口，按客户端 IP。有 Redis 时额度跨副本共享；只有 L1 时
  回退到进程内 deque（单节点）。认证端点用更严格的额度。
- 安全响应头（nosniff、DENY 嵌入、HSTS 等）。
- 认证与租户操作的结构化审计日志。
- 生产环境在网关（Nginx / CLB）再收紧 CORS。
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

# 这里不调 basicConfig：它在 import 时执行，会和 uvicorn 自己的日志配置抢跑。
# root logger 由 backend.core.logging 统一负责。
audit_log = logging.getLogger("slimtrack.audit")


def client_ip(request) -> str:
    """解析调用方 IP；只有显式开启时才信任 X-Forwarded-For。

    生产环境 socket 对端永远是网关，直接用 `request.client.host` 会让全站
    共用一个限流桶，审计日志也只会记网关地址。XFF 任何客户端都能伪造，
    所以必须显式开启，而且只取最左边一项。
    """
    if TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """按 IP 的滑动窗口。

    以前限制 120/分钟，正常会话就能超：一次页面加载打 6-8 个 API，开三个
    标签页就三倍。600 保留了防护形状，又不惩罚正常使用；/auth 仍保持 10，
    因为那里面对的是撞库。

    拒绝路径省掉两笔开销：本地 deque 直接把超过 2 倍额度的调用拒掉，不碰
    Redis；Redis 本身对每个 *放行* 请求跑一次 ZSET 事务（4 条命令），放在
    worker 线程里。100 并发时线程池是瓶颈：p99 380ms，几乎都耗在那些本来
    就要被拒的请求排队等 limiter 上。
    """

    def __init__(self, app, max_requests: int = 600, window_seconds: int = 60,
                 auth_max: int = 10, remote_limiter=None):
        super().__init__(app)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.auth_max = auth_max
        self.remote_limiter = remote_limiter
        self._hits: dict[str, Deque[float]] = defaultdict(deque)
        # 和 _hits 分开的桶：这里只回答“这个调用方是不是已经超得太多，
        # 再去问 Redis 也没意义”。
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
        # /metrics 每隔几秒就被监控抓一次，绝不限流。
        if path in ("/health", "/ready", "/metrics", "/favicon.ico", "/") or not path.startswith("/api/"):
            return await call_next(request)

        caller_ip = client_ip(request)
        is_auth = path.startswith("/api/v2/auth")
        limit = self.auth_max if is_auth else self.max_requests
        key = f"{caller_ip}:{'auth' if is_auth else 'api'}"

        # 先做便宜的本地筛选：超过 2 倍额度的调用方直接在这里拒掉，
        # 避免一阵突发请求每个都去占线程池、跑 Redis 事务，最后只为拿一个 429。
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
    """前端静态资源的缓存策略。

    资源按文件名提供（没有内容哈希），所以用短 TTL + 强制再验证，而不是
    长期 immutable 缓存；否则一次部署会让用户继续用旧 JS。HTML 绝不能缓存。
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
            # 用 stale-while-revalidate 而不是 must-revalidate：5 分钟后浏览器
            # 先秒出缓存副本，再后台刷新；部署不会让页面加载卡在一次往返上。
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
    """输出一条结构化审计日志。"""
    kv = " ".join(f"{k}={v}" for k, v in extra.items())
    audit_log.info("action=%s user_id=%s %s", action, user_id, kv)
