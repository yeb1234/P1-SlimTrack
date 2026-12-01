"""进程内的 Agent 注册表，带 TTL + LRU。

为什么要有界：每个 SlimTrackAgent 都持有两个 HTTP 客户端和对话历史，
无界的 `dict[user_id, agent]` 会随租户增长泄漏内存。TTL 还能限制内嵌档案
快照的过期程度。

注意：这是进程内的。多副本各自保留自己的 Agent——可以接受，因为 Agent 只
缓存档案 + 历史，并在 refresh() 时重读；它不持有权威状态。
"""

import threading
import time
from collections import OrderedDict

from .chat import SlimTrackAgent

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
            _cache.pop(user_id, None)     # 已过期
        _stats["misses"] += 1

    agent = SlimTrackAgent(user_id)       # 构造很慢：放在锁外
    with _lock:
        _cache[user_id] = (agent, now)
        _cache.move_to_end(user_id)
        while len(_cache) > MAX_AGENTS:
            _cache.popitem(last=False)
            _stats["evictions"] += 1
    return agent


def refresh(user_id: str) -> None:
    """缓存里存在 Agent 时，重新加载它的档案。"""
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
