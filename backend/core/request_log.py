"""逐请求日志。

每个请求一行，带一个 request id；该请求内的其他日志行都通过 logging_setup
里的 ContextVar 继承它。这个 id 会回写到 X-Request-ID，用户报“请求 abc123
失败了”时，一次 grep 就能拿到完整故事。

探针端点跳过：/health 和 /ready 每几秒调一次，否则会占日志的 95%。

身份：`user=` 字段是从 Authorization header 里读到的 JWT `sub`。这里**不**
校验 token——只用于日志归属，路由仍会独立鉴权。原始 token 绝不写日志；
没有 bearer token 的请求记为 `-`。
"""

import base64
import json
import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware

from .logging import ensure_logging, request_id_var
from .security import client_ip

log = logging.getLogger("slimtrack.request")

# 不记：存活探针和指标抓取会淹没真实流量。
SKIP_PATHS = ("/health", "/ready", "/metrics", "/favicon.ico")


def _bearer_sub(request) -> str:
    """从 Bearer JWT 里读 `sub`，不校验签名。

    没有 bearer token、token 格式错误或没有 sub claim 时返回 `-`。token 字符串
    本身绝不返回、绝不写日志。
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

        # 尊重上游 id（网关、负载均衡），让 trace 串起来；
        # 限制长度，防止恶意 header 把每一行日志撑大。
        rid = (request.headers.get("x-request-id") or uuid.uuid4().hex[:12])[:64]
        token = request_id_var.set(rid)
        started = time.perf_counter()
        user = _bearer_sub(request)

        try:
            response = await call_next(request)
        except Exception:
            # 没有它时，500 完全没有日志行：docker logs 只显示
            # 启动信息，失败只能本地复现才能看到堆栈。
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

        # 保持 extra 最小：只带 formatter 认识的字段，这样
        # LogRecord 键冲突不会悄悄吞掉整行。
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
