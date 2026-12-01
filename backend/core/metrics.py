"""极简 Prometheus 指标埋点（不引入额外依赖）。

为什么手写而不用 prometheus_client：exposition 格式足够简单，为约 80 行
代码加一个依赖对本项目不划算。真正有意思的是**标签基数控制**——导出路径
会被归一化（`/api/v1/users/u_ab12/snapshot` -> `/api/v1/users/{user_id}/snapshot`），
否则每个 user id 都会新建一条时间序列，把抓取端撑爆。
"""

import re
import threading
import time
from collections import defaultdict

BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

_lock = threading.Lock()
_requests: "defaultdict[tuple, int]" = defaultdict(int)
_bucket_counts: "defaultdict[tuple, list[int]]" = defaultdict(lambda: [0] * len(BUCKETS))
_duration_sum: "defaultdict[tuple, float]" = defaultdict(float)
_duration_count: "defaultdict[tuple, int]" = defaultdict(int)
_in_progress = 0

# /api/v1/users/ 下的固定子资源（路径里没有 user_id 段）。
_USER_SECTION_ENDPOINTS = {
    "profile", "body-state", "habits", "dietary-preferences", "events", "food-dislike",
}


def normalize_path(path: str) -> str:
    """Fallback normaliser used only when Starlette did not attach a route.

    The primary source of truth is `scope["route"].path` (the actual route
    template) — regex guessing produced two real bugs: `/profile/<id>` lost its
    prefix, and `/api/v1/users/food-dislike/<中文>` was misread as
    `/api/v1/users/{user_id}/<中文>`, leaking the food name into a label.
    """
    if path.startswith("/SlimTrack_files/"):
        return "/SlimTrack_files/{path}"

    if path.startswith("/api/v1/users/"):
        rest = path[len("/api/v1/users/"):]
        parts = rest.split("/", 1)
        head = parts[0]
        tail = ("/" + parts[1]) if len(parts) > 1 else ""
        if head in _USER_SECTION_ENDPOINTS:
            # 固定端点：/api/v1/users/<section>[/...]
            if head == "food-dislike" and tail:
                return "/api/v1/users/food-dislike/{food}"
            return "/api/v1/users/" + head + tail
        return "/api/v1/users/{user_id}" + tail

    if path.startswith("/profile/") and path.count("/") == 2:
        return "/profile/{user_id}"

    return path


def path_template(scope: dict, path: str) -> str:
    """优先用匹配到的路由模板，取不到再走启发式。

    路由模板天然对基数安全（里面是 `{user_id}` 而不是真实 id），而且会随路由
    变更自动更新。
    """
    route = scope.get("route")
    template = getattr(route, "path", None) if route is not None else None
    if template:
        if template.startswith("/SlimTrack_files"):
            return "/SlimTrack_files/{path}"
        return template
    if route is None:
        return "<unmatched>"
    return normalize_path(path)


def observe(method: str, path: str, status: int, seconds: float) -> None:
    key = (method, path, str(status))
    with _lock:
        _requests[key] += 1
        _duration_sum[key] += seconds
        _duration_count[key] += 1
        buckets = _bucket_counts[key]
        for i, boundary in enumerate(BUCKETS):
            if seconds <= boundary:
                buckets[i] += 1      # 构造上就是累计值


def inc_in_progress(delta: int) -> None:
    global _in_progress
    with _lock:
        _in_progress += delta


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _label_pairs(key: tuple) -> str:
    method, path, status = key
    return (f'method="{_escape(method)}",path="{_escape(path)}",'
            f'status="{_escape(status)}"')


def render() -> str:
    """生成 Prometheus 文本 exposition 格式（version 0.0.4）。"""
    lines: list[str] = []

    with _lock:
        requests_snapshot = dict(_requests)
        buckets_snapshot = {k: list(v) for k, v in _bucket_counts.items()}
        sum_snapshot = dict(_duration_sum)
        count_snapshot = dict(_duration_count)
        in_progress = _in_progress

    lines += [
        "# HELP slimtrack_http_requests_total Total HTTP requests by route.",
        "# TYPE slimtrack_http_requests_total counter",
    ]
    for key in sorted(requests_snapshot):
        lines.append(f"slimtrack_http_requests_total{{{_label_pairs(key)}}} {requests_snapshot[key]}")

    lines += [
        "# HELP slimtrack_http_request_duration_seconds Request latency.",
        "# TYPE slimtrack_http_request_duration_seconds histogram",
    ]
    for key in sorted(buckets_snapshot):
        labels = _label_pairs(key)
        for boundary, count in zip(BUCKETS, buckets_snapshot[key]):
            lines.append(
                f'slimtrack_http_request_duration_seconds_bucket{{{labels},le="{boundary}"}} {count}'
            )
        total = count_snapshot.get(key, 0)
        lines.append(
            f'slimtrack_http_request_duration_seconds_bucket{{{labels},le="+Inf"}} {total}'
        )
        lines.append(
            f"slimtrack_http_request_duration_seconds_sum{{{labels}}} {sum_snapshot.get(key, 0.0):.6f}"
        )
        lines.append(
            f"slimtrack_http_request_duration_seconds_count{{{labels}}} {total}"
        )

    lines += [
        "# HELP slimtrack_http_requests_in_flight Requests currently being served.",
        "# TYPE slimtrack_http_requests_in_flight gauge",
        f"slimtrack_http_requests_in_flight {in_progress}",
    ]

    # ---- 业务 gauge（尽力而为：绝不让抓取失败） ----
    # storage.health() 会发查询；15 秒抓一次意味着光指标就
    # 每天约 5.7k 次查询。短缓存让抓取不落到 DB，
    # 同时保持足够新鲜，能用于告警。
    health = _storage_health()

    # ---- 缓存 gauge ----
    try:
        from backend.core import cache
        stats = cache.stats()
        lines += [
            "# HELP slimtrack_cache_l1_hit_ratio L1 cache hit ratio.",
            "# TYPE slimtrack_cache_l1_hit_ratio gauge",
            f"slimtrack_cache_l1_hit_ratio {float(stats.get('hit_rate') or 0)}",
            "# HELP slimtrack_cache_l1_entries Entries currently held in L1.",
            "# TYPE slimtrack_cache_l1_entries gauge",
            f"slimtrack_cache_l1_entries {int(stats.get('size') or 0)}",
            "# HELP slimtrack_cache_singleflight_coalesced Requests merged by singleflight.",
            "# TYPE slimtrack_cache_singleflight_coalesced counter",
            f"slimtrack_cache_singleflight_coalesced {int(stats.get('coalesced_requests') or 0)}",
        ]
        l2 = stats.get("l2") or {}
        if l2.get("keys") is not None:
            lines += [
                "# HELP slimtrack_redis_keys Keys in the L2 cache database.",
                "# TYPE slimtrack_redis_keys gauge",
                f"slimtrack_redis_keys {int(l2['keys'])}",
            ]
    except Exception:
        pass

    if health:
        lines += [
            "# HELP slimtrack_db_pool_size PostgreSQL connection pool size.",
            "# TYPE slimtrack_db_pool_size gauge",
            f"slimtrack_db_pool_size {int(health.get('pool_size') or 0)}",
            "# HELP slimtrack_db_rls_enforced 1 when the app role cannot bypass RLS.",
            "# TYPE slimtrack_db_rls_enforced gauge",
            f"slimtrack_db_rls_enforced {1 if health.get('rls_enforced') else 0}",
        ]

    return "\n".join(lines) + "\n"


_health_cache: dict = {"at": 0.0, "value": None}


def _storage_health(ttl: float = 30.0) -> dict:
    now = time.time()
    if _health_cache["value"] is None or now - _health_cache["at"] > ttl:
        try:
            from backend.db.storage import get_storage
            _health_cache["value"] = get_storage().health()
        except Exception:
            _health_cache["value"] = {}
        _health_cache["at"] = now
    return _health_cache["value"] or {}


class MetricsMiddleware:
    """ASGI 中间件（没有 BaseHTTPMiddleware 的额外开销）。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        if path == "/metrics":          # 不统计抓取本身
            return await self.app(scope, receive, send)

        started = time.perf_counter()
        inc_in_progress(1)
        status_holder = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_holder["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            inc_in_progress(-1)
            observe(
                scope.get("method", "GET"),
                path_template(scope, path),
                status_holder["code"],
                time.perf_counter() - started,
            )
