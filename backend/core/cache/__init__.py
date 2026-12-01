"""Cache facade: L1 always on, L2 optional, singleflight on miss.

Read path:  L1 -> L2 -> loader(DB) -> backfill L1 (+L2)
Write path: invalidate L1 + L2 (cache-aside)

Singleflight matters here: a hot snapshot key expiring at the same moment
across 50 concurrent requests would otherwise hammer Postgres 50 times
("cache breakdown" / 击穿). We let one request load and make the rest wait.
"""

import copy
import threading

from ..config import CACHE_L1_MAXSIZE, CACHE_L1_TTL
from .l1 import TTLLRUCache

_l1 = TTLLRUCache(maxsize=CACHE_L1_MAXSIZE, default_ttl=CACHE_L1_TTL)
_l2 = None

_inflight: dict[str, threading.Event] = {}
_inflight_lock = threading.Lock()
_coalesced = 0


def attach_l2(l2) -> None:
    global _l2
    _l2 = l2


def detach_l2() -> None:
    """Release the L2 connection on shutdown."""
    global _l2
    if _l2 is not None:
        try:
            _l2.client.close()
        except Exception:
            pass
        _l2 = None


def profile_key(uid: str) -> str:
    return f"slimtrack:v1:profile:{uid}"


def snapshot_key(uid: str) -> str:
    return f"slimtrack:v1:snapshot:{uid}"


def events_key(uid: str) -> str:
    return f"slimtrack:v1:events:{uid}"


def agent_key(uid: str) -> str:
    return f"slimtrack:v1:agent:{uid}"


def _copy(value):
    return copy.deepcopy(value) if value is not None else None


def get(key: str):
    value = _l1.get(key)
    if value is None and _l2 is not None:
        try:
            value = _l2.get(key)
        except Exception:
            value = None
        if value is not None:
            _l1.set(key, value)          # promote L2 hit into L1
    return _copy(value)


def set(key: str, value, ttl: int = None) -> None:
    _l1.set(key, value, ttl)
    if _l2 is not None:
        try:
            _l2.set(key, value, ttl)
        except Exception:
            pass                          # cache write failure must not fail the request


def get_or_set(key: str, loader, ttl: int = None):
    value = get(key)
    if value is not None:
        return value

    global _coalesced
    with _inflight_lock:
        event = _inflight.get(key)
        if event is None:
            event = threading.Event()
            _inflight[key] = event
            leader = True
        else:
            leader = False
            _coalesced += 1

    if not leader:
        event.wait(timeout=3.0)
        value = get(key)
        if value is not None:
            return value            # leader filled it while we waited
        # leader failed or timed out -> fall through and load ourselves

    try:
        value = loader()
        set(key, value, ttl)
        return _copy(value)
    finally:
        with _inflight_lock:
            if _inflight.get(key) is event:
                _inflight.pop(key, None)
        event.set()


def delete(key: str) -> None:
    _l1.delete(key)
    if _l2 is not None:
        try:
            _l2.delete(key)
        except Exception:
            pass


def invalidate_user(uid: str) -> None:
    """Drop every cached key belonging to one tenant."""
    for key in (profile_key(uid), snapshot_key(uid), events_key(uid), agent_key(uid)):
        delete(key)


def stats() -> dict:
    result = _l1.stats()
    result["coalesced_requests"] = _coalesced
    result["l2"] = _l2.stats() if _l2 is not None else None
    return result
