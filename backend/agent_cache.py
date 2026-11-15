"""Process-local agent registry with TTL + LRU.

Why a bounded cache: each SlimTrackAgent holds two HTTP clients plus the
conversation history, so an unbounded `dict[user_id, agent]` leaks memory as
tenants grow. TTL also bounds staleness of the embedded profile snapshot.

Note: this is per-process. Multiple replicas each keep their own agents —
acceptable because the agent only caches profile + history and re-reads on
refresh(); it holds no authoritative state.
"""

import threading
import time
from collections import OrderedDict

from .agent import SlimTrackAgent

MAX_AGENTS = 64
TTL_SECONDS = 1800

_cache: "OrderedDict[str, tuple[SlimTrackAgent, float]]" = OrderedDict()
_lock = threading.Lock()
_stats = {"hits": 0, "misses": 0, "evictions": 0}


def get_agent(user_id: str = "default") -> SlimTrackAgent:
    now = time.time()
    with _lock:
        entry = _cache.get(user_id)
        if entry and now - entry[1] < TTL_SECONDS:
            _cache.move_to_end(user_id)
            _cache[user_id] = (entry[0], now)
            _stats["hits"] += 1
            return entry[0]
        if entry:
            _cache.pop(user_id, None)     # expired
        _stats["misses"] += 1

    agent = SlimTrackAgent(user_id)       # construction is slow: outside the lock
    with _lock:
        _cache[user_id] = (agent, now)
        _cache.move_to_end(user_id)
        while len(_cache) > MAX_AGENTS:
            _cache.popitem(last=False)
            _stats["evictions"] += 1
    return agent


def refresh(user_id: str) -> None:
    """Reload profile in the cached agent, if one exists."""
    with _lock:
        entry = _cache.get(user_id)
    if entry:
        try:
            entry[0].refresh_profile()
        except Exception:
            with _lock:
                _cache.pop(user_id, None)


def drop(user_id: str) -> None:
    with _lock:
        _cache.pop(user_id, None)


def stats() -> dict:
    with _lock:
        total = _stats["hits"] + _stats["misses"]
        return {
            "size": len(_cache),
            "max": MAX_AGENTS,
            "ttl_seconds": TTL_SECONDS,
            "hits": _stats["hits"],
            "misses": _stats["misses"],
            "evictions": _stats["evictions"],
            "hit_rate": round(_stats["hits"] / total, 3) if total else 0.0,
        }
