"""Tests for storage abstraction + cache behaviour (file backend)."""
import sys
import uuid

sys.path.insert(0, ".")

from backend.core import cache
from backend.core.config import STORAGE_BACKEND
from backend.db.storage import get_storage
from backend.db.profiles import get_profile, save_profile
from backend.db.data_store import build_user_snapshot, read_events, append_event
from backend.core import auth

PASSED = []


def check(name, cond):
    assert cond, "FAILED: " + name
    PASSED.append(name)
    print("PASS", name)


def main():
    # Mirror app startup so L2 is exercised too (degrades gracefully if Redis is down).
    from backend.core.cache import bootstrap
    bootstrap.init_cache()
    check("backend follows config", get_storage().name == STORAGE_BACKEND)

    uid = "st_" + uuid.uuid4().hex[:8]
    other = "st_" + uuid.uuid4().hex[:8]

    # --- profile cache-aside ---
    p1 = get_profile(uid)               # miss -> load
    h0 = cache.stats()["hits"]
    p2 = get_profile(uid)               # should hit
    check("profile L1 cache hit", cache.stats()["hits"] > h0 and p2["name"] == p1["name"])

    save_profile(uid, {"name": "缓存测试用户", "weight": 61.5})
    p3 = get_profile(uid)               # invalidated -> fresh
    check("write invalidates profile cache", p3["name"] == "缓存测试用户" and p3["weight"] == 61.5)

    check("tenant isolation (other user untouched)", get_profile(other)["name"] == "陈明")

    # --- snapshot cache ---
    s1 = build_user_snapshot(uid)
    h1 = cache.stats()["hits"]
    s2 = build_user_snapshot(uid)
    check("snapshot L1 cache hit", cache.stats()["hits"] > h1 and s2["body_state"]["current_weight_kg"] == 61.5)

    # --- events cache invalidation on append ---
    assert read_events(uid) == []
    append_event(uid, {"event_type": "weight_recorded", "payload": {"value_kg": 60.2}})
    ev = read_events(uid)
    check("append invalidates events cache", len(ev) == 1 and ev[0]["payload"]["value_kg"] == 60.2)
    check("append invalidates snapshot cache", build_user_snapshot(uid)["body_state"]["current_weight_kg"] == 60.2)

    # --- identity via storage abstraction ---
    uname = "st_" + uuid.uuid4().hex[:8]
    new_uid, token = auth.create_user(uname, "secret123")
    check("auth register via abstraction", auth.verify_token(token) == new_uid)
    check("auth login via abstraction", auth.authenticate(uname, "secret123") is not None)
    check("auth rejects wrong password", auth.authenticate(uname, "wrongpass") is None)

    print("\nALL %d CHECKS PASSED" % len(PASSED))
    print("cache stats:", cache.stats())


if __name__ == "__main__":
    main()
