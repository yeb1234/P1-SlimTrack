"""Minimal Prometheus instrumentation (no extra dependency).

Why hand-rolled instead of prometheus_client: the exposition format is simple
enough, and adding a dependency for ~80 lines would be a worse trade for this
project. The interesting part is **label cardinality control** — exported paths
are normalised (`/api/v1/users/u_ab12/snapshot` -> `/api/v1/users/{user_id}/snapshot`),
otherwise every user id would create a new time series and blow up the scraper.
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

_USER_IN_PATH = re.compile(r"(/api/v1/users/)[^/]+(/.*)?$")
_PROFILE_PATH = re.compile(r"^(/profile/)[^/]+$")
_RESOURCE_USER = re.compile(r"^(slimtrack://users/)[^/]+(/.*)?$")


def normalize_path(path: str) -> str:
    """Collapse identifiers so label cardinality stays bounded."""
    if path.startswith("/api/v1/users/"):
        m = _USER_IN_PATH.match(path)
        if m:
            return m.group(1) + "{user_id}" + (m.group(2) or "")
    m = _PROFILE_PATH.match(path)
    if m:
        return "{user_id}"
    if path.startswith("/profile/"):
        return "/profile/{user_id}"
    return path


def observe(method: str, path: str, status: int, seconds: float) -> None:
    key = (method, normalize_path(path), str(status))
    with _lock:
        _requests[key] += 1
        _duration_sum[key] += seconds
        _duration_count[key] += 1
        buckets = _bucket_counts[key]
        for i, boundary in enumerate(BUCKETS):
            if seconds <= boundary:
                buckets[i] += 1      # cumulative by construction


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
    """Produce Prometheus text exposition format (version 0.0.4)."""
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

    # ---- business gauges (best effort: never fail the scrape) ----
    try:
        from backend import cache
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

    try:
        from backend.storage import get_storage
        health = get_storage().health()
        lines += [
            "# HELP slimtrack_db_pool_size PostgreSQL connection pool size.",
            "# TYPE slimtrack_db_pool_size gauge",
            f"slimtrack_db_pool_size {int(health.get('pool_size') or 0)}",
            "# HELP slimtrack_db_rls_enforced 1 when the app role cannot bypass RLS.",
            "# TYPE slimtrack_db_rls_enforced gauge",
            f"slimtrack_db_rls_enforced {1 if health.get('rls_enforced') else 0}",
        ]
    except Exception:
        pass

    return "\n".join(lines) + "\n"


class MetricsMiddleware:
    """ASGI middleware (no BaseHTTPMiddleware overhead)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        if path == "/metrics":          # don't measure the scrape itself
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
                scope.get("method", "GET"), path, status_holder["code"],
                time.perf_counter() - started,
            )
