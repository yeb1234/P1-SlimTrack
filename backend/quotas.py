"""Per-tenant quotas.

Multi-tenancy is not only "can A see B's data" — it is also "can one tenant
starve the others". Two resources are shared across all tenants and need a
ceiling:

1. **The event log.** A client in a retry loop can grow one tenant's table
   without bound. Indices keep queries fast for a while, but growth is
   unbounded and the cost is paid by every query on the table.
2. **The LLM budget.** Chat and report calls share one provider account. A
   single client looping on /chat spends the budget for the whole install and,
   at the provider's rate limit, degrades responses for everyone.

Both limits are deliberately far above normal use: these are abuse ceilings,
not product tiers. A person logging three meals and a weight reading every day
for ten years writes roughly 15k events; 20000 leaves headroom.

Counters are non-atomic read-modify-write. At the concurrency this app targets
(one person, a handful of tabs) the drift is a few counts per minute, which is
irrelevant for an abuse ceiling. Making it atomic would mean a Lua script or
INCRBY on the Redis client for no practical gain here.
"""

from datetime import datetime, timedelta, timezone

from backend import cache

BUSINESS_TZ = timezone(timedelta(hours=8))

MAX_EVENTS_PER_USER = 20000
LLM_CALLS_PER_DAY = 300


class QuotaExceeded(Exception):
    """Raised by the write path when a tenant is over its storage ceiling."""

    def __init__(self, used: int, limit: int):
        self.used = used
        self.limit = limit
        super().__init__(f"event quota exceeded: {used}/{limit}")


def _today() -> str:
    return datetime.now(BUSINESS_TZ).date().isoformat()


def event_count(user_id: str, refresh: bool = False) -> int:
    """Cached row count for one tenant (60s TTL)."""
    from backend.storage import get_storage

    key = f"quota:events:{user_id}"
    if not refresh:
        cached = cache.get(key)
        if cached is not None:
            return int(cached)
    used = get_storage().events.count(user_id)
    cache.set(key, used, ttl=60)
    return used


def note_event_written(user_id: str) -> None:
    """Bump the cached counter instead of invalidating it (avoids a count per write)."""
    key = f"quota:events:{user_id}"
    cached = cache.get(key)
    if cached is not None:
        cache.set(key, int(cached) + 1, ttl=60)


def ensure_event_quota(user_id: str) -> None:
    """Raise QuotaExceeded before the write, not after."""
    used = event_count(user_id)
    if used >= MAX_EVENTS_PER_USER:
        raise QuotaExceeded(used, MAX_EVENTS_PER_USER)


def llm_quota(user_id: str, limit: int = LLM_CALLS_PER_DAY) -> tuple[bool, int, int]:
    """Consume one LLM call from today's budget. Returns (allowed, used, limit)."""
    key = f"quota:llm:{user_id}:{_today()}"
    used = int(cache.get(key) or 0)
    if used >= limit:
        return False, used, limit
    cache.set(key, used + 1, ttl=86400)
    return True, used + 1, limit
