"""Redis role tests: L2 cache, distributed limiter, token revocation, singleflight."""
import os
import sys
import threading
import time
import uuid

sys.path.insert(0, ".")

from backend.core import cache
from backend.core.cache import bootstrap
from backend.core.cache.redis_cache import RedisCache, RedisRateLimiter, TokenRevocation

PASSED = []


def check(name, cond):
    assert cond, "FAILED: " + name
    PASSED.append(name)
    print("PASS", name)


def main():
    url = os.getenv("REDIS_URL")
    if not url:
        print("SKIP: REDIS_URL not set")
        return

    # --- bootstrap attaches L2 ---
    state = bootstrap.init_cache()
    check("L2 attached via bootstrap", state["l2"] == "connected")
    check("rate limiter attached", state["limiter"] is not None)
    check("revocation store attached", state["revocation"] is not None)

    # --- L2 survives an L1 flush (simulates process restart / another replica) ---
    key = "test:l2:" + uuid.uuid4().hex
    payload = {"user": "u1", "weight": 66.6, "tags": ["a", "b"]}
    cache.set(key, payload)
    cache._l1.clear()                       # drop L1 only
    restored = cache.get(key)
    check("L2 read after L1 flush", restored == payload)

    # --- tenant key isolation ---
    k1, k2 = cache.profile_key("u_a"), cache.profile_key("u_b")
    check("tenant cache keys differ", k1 != k2 and "u_a" in k1 and "u_b" in k2)

    # --- distributed sliding-window limiter ---
    limiter = RedisRateLimiter(url)
    rl_key = "test:" + uuid.uuid4().hex
    results = [limiter.allow(rl_key, limit=3, window_seconds=60)[0] for _ in range(5)]
    check("limiter allows exactly the quota", results == [True, True, True, False, False])
    check("limiter isolates keys", limiter.allow("test:" + uuid.uuid4().hex, 3, 60)[0] is True)

    # --- token revocation ---
    rev = TokenRevocation(url)
    token = "header.payload.sig-" + uuid.uuid4().hex
    rev.revoke(token, 30)
    check("token revoked", rev.is_revoked(token) is True)
    check("other tokens unaffected", rev.is_revoked(token + "x") is False)

    # --- singleflight: 10 concurrent misses must load once ---
    calls = []

    def loader():
        calls.append(1)
        time.sleep(0.15)
        return {"loaded_at": time.time()}

    sf_key = "test:sf:" + uuid.uuid4().hex
    threads = [
        threading.Thread(target=lambda: cache.get_or_set(sf_key, loader))
        for _ in range(10)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    check("singleflight coalesces concurrent misses", len(calls) == 1)

    print("\nALL %d REDIS CHECKS PASSED" % len(PASSED))
    print("cache stats:", cache.stats())


if __name__ == "__main__":
    main()
