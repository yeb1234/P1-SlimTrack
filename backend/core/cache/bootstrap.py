"""尽力而为的缓存初始化。

规则：缓存故障绝不能拖垮 API。Redis 连不上就记日志，保持仅 L1 模式，并回退
到进程内限流器。
"""

import logging

from ..config import REDIS_ENABLED, REDIS_URL
from . import attach_l2
from .redis_cache import RedisCache, RedisRateLimiter, TokenRevocation

log = logging.getLogger("slimtrack.cache")

STATE = {
    "enabled": REDIS_ENABLED,
    "l2": None,
    "limiter": None,
    "revocation": None,
    "error": None,
}


def snapshot() -> dict:
    """缓存接线的 JSON 安全视图（绝不暴露客户端对象）。"""
    return {
        "enabled": STATE["enabled"],
        "l2": STATE["l2"],
        "distributed_rate_limit": STATE["limiter"] is not None,
        "token_revocation": STATE["revocation"] is not None,
        "error": STATE["error"],
    }


def init_cache() -> dict:
    if not REDIS_ENABLED or not REDIS_URL:
        STATE["error"] = "disabled"
        return STATE
    try:
        cache = RedisCache(REDIS_URL)
        attach_l2(cache)
        STATE["l2"] = "connected"
    except Exception as exc:
        STATE["error"] = f"L2 unavailable: {exc}"
        log.warning("Redis L2 unavailable, running L1-only: %s", exc)
        return STATE

    try:
        STATE["limiter"] = RedisRateLimiter(REDIS_URL)
        STATE["revocation"] = TokenRevocation(REDIS_URL)
    except Exception as exc:
        STATE["error"] = f"rate limiter/revocation unavailable: {exc}"
        log.warning("Redis limiter unavailable, falling back to in-memory: %s", exc)

    log.info("Redis L2 cache + distributed rate limit + token revocation enabled")
    return STATE
