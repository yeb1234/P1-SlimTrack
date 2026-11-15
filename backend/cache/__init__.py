"""Cache facade.

L1 (process-local) is always on. L2 (Redis) is optional and attached at
startup in production. Business code calls this facade only, so switching
cache tiers never touches callers.
"""

import copy

from ..config import CACHE_L1_MAXSIZE, CACHE_L1_TTL
from .l1 import TTLLRUCache

_l1 = TTLLRUCache(maxsize=CACHE_L1_MAXSIZE, default_ttl=CACHE_L1_TTL)
_l2 = None


def attach_l2(l2) -> None:
    global _l2
    _l2 = l2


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
        value = _l2.get(key)          # L2 hit -> promote to L1
        if value is not None:
            _l1.set(key, value)
    return _copy(value)


def set(key: str, value, ttl: int = None) -> None:
    _l1.set(key, value, ttl)
    if _l2 is not None:
        _l2.set(key, value, ttl)


def get_or_set(key: str, loader, ttl: int = None):
    value = get(key)
    if value is not None:
        return value
    value = loader()
    set(key, value, ttl)
    return _copy(value)


def delete(key: str) -> None:
    _l1.delete(key)
    if _l2 is not None:
        _l2.delete(key)


def invalidate_user(uid: str) -> None:
    """Drop every cached key belonging to one tenant."""
    for key in (profile_key(uid), snapshot_key(uid), events_key(uid), agent_key(uid)):
        delete(key)


def stats() -> dict:
    result = _l1.stats()
    result["l2"] = _l2.name if _l2 else None
    return result
