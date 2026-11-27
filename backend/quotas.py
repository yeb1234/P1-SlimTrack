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
import threading

from backend import cache
from backend.config import LLM_TOKENS_PER_DAY

BUSINESS_TZ = timezone(timedelta(hours=8))

MAX_EVENTS_PER_USER = 20000
LLM_CALLS_PER_DAY = 300

# The quota counter is a read-modify-write. At report-burst concurrency two
# requests can read the same value and both admit; the lock makes the in-process
# check+increment atomic. (Redis is the L2 cache, but the current deployment is
# a single API process; this is the only writer that matters here.)
_quota_lock = threading.Lock()


class QuotaExceeded(Exception):
    """Raised by the write path when a tenant is over its storage ceiling."""

    def __init__(self, used: int, limit: int):
        self.used = used
        self.limit = limit
        super().__init__(f"event quota exceeded: {used}/{limit}")


def _today() -> str:
    return datetime.now(BUSINESS_TZ).date().isoformat()


def limits_for(user_id: str) -> tuple[int, int]:
    """Per-tenant ceilings: (event_quota, llm_daily_quota).

    Read from app_users so a single tenant can be raised or capped without a
    deploy — NULL means "use the global default". Cached 5 minutes because it
    is read on every write and every AI call.
    """
    key = f"quota:limits:{user_id}"
    cached = cache.get(key)
    if cached:
        return int(cached[0]), int(cached[1])

    from backend.storage import get_storage

    try:
        record = get_storage().users.get_record(user_id) or {}
    except Exception:
        record = {}
    event_limit = int(record.get("event_quota") or MAX_EVENTS_PER_USER)
    llm_limit = int(record.get("llm_daily_quota") or LLM_CALLS_PER_DAY)
    cache.set(key, (event_limit, llm_limit), ttl=300)
    return event_limit, llm_limit


def _audit(user_id: str, action: str, detail: dict) -> None:
    """Audit must never break the request that triggered it."""
    try:
        from backend.storage import get_storage

        get_storage().users.record_audit(user_id, action, detail)
    except Exception:
        pass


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
    limit, _llm = limits_for(user_id)
    used = event_count(user_id)
    if used >= limit:
        _audit(user_id, "event_quota_exceeded", {"used": used, "limit": limit})
        raise QuotaExceeded(used, limit)


def llm_quota(user_id: str, limit: int = 0) -> tuple[bool, int, int]:
    """Consume one LLM call from today's budget. Returns (allowed, used, limit).

    `limit` defaults to the tenant's own ceiling from app_users.
    """
    if not limit:
        _event_limit, limit = limits_for(user_id)
    key = f"quota:llm:{user_id}:{_today()}"
    with _quota_lock:
        used = int(cache.get(key) or 0)
        if used >= limit:
            _audit(user_id, "llm_quota_exceeded", {"used": used, "limit": limit})
            return False, used, limit
        cache.set(key, used + 1, ttl=86400)
    return True, used + 1, limit


# ── Token budget ──────────────────────────────────────────────────────────────
# The call-count quota above answers "how many times"; this answers "how
# expensive". A single detailed report with a full profile system prompt costs
# ~2k prompt tokens before the user types anything, so 300 calls/day could
# still be millions of tokens. Both are abuse ceilings, not product tiers.

def note_llm_tokens(user_id: str, prompt, completion) -> int:
    """Add one call's usage to today's counter and return the charge.

    `unknown` (provider did not report usage) is ignored rather than guessed:
    charging a made-up number would silently eat a legitimate budget. Such a
    caller is still bounded by the call-count quota.
    """
    total = 0
    for value in (prompt, completion):
        if isinstance(value, int) and value > 0:
            total += value
    if total <= 0:
        return 0
    key = f"quota:tokens:{user_id}:{_today()}"
    with _quota_lock:
        used = int(cache.get(key) or 0)
        cache.set(key, used + total, ttl=86400)
    return total


def llm_token_usage(user_id: str) -> tuple[int, int]:
    """(used, limit) for today's token budget."""
    return int(cache.get(f"quota:tokens:{user_id}:{_today()}") or 0), LLM_TOKENS_PER_DAY


def ensure_token_budget(user_id: str, estimate: int = 0) -> tuple[bool, int, int]:
    """Refuse before the model call when the budget is already spent.

    Checked before the call, like ensure_event_quota: rejecting afterwards
    would mean the money is gone and only the error is saved.
    """
    used, limit = llm_token_usage(user_id)
    if used + max(0, estimate) >= limit:
        _audit(user_id, "llm_token_budget_exceeded", {"used": used, "limit": limit})
        return False, used, limit
    return True, used, limit
