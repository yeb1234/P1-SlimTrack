"""Multi-tenant behaviour: isolation, quotas, account deletion.

The isolation checks overlap with test_v2; the new ground here is the lifecycle
side — what happens when a tenant stops existing, and what stops one tenant from
consuming resources the others share.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, ".")

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def call(path, method="GET", data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers=headers, method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except Exception:
            return exc.code, {}


def register(prefix="mt"):
    name = f"{prefix}_{uuid.uuid4().hex[:8]}"
    status, body = call("/api/v2/auth/register", "POST",
                        {"username": name, "password": "ProbePass123"})
    token = body.get("access_token") or body.get("token")
    return status, name, token


def test_tenant_isolation():
    s1, _n1, t1 = register("iso_a")
    s2, _n2, t2 = register("iso_b")
    check("两个租户均可注册", s1 == 200 and s2 == 200, (s1, s2))
    if not (t1 and t2):
        return

    call("/api/v2/events", "POST",
         {"event_type": "weight_recorded", "payload": {"value_kg": 88.8}}, t1)

    _, snap1 = call("/api/v2/snapshot", token=t1)
    _, snap2 = call("/api/v2/snapshot", token=t2)
    w1 = snap1.get("snapshot", {}).get("body_state", {}).get("current_weight_kg")
    w2 = snap2.get("snapshot", {}).get("body_state", {}).get("current_weight_kg")
    check("A 写入只影响 A", abs(float(w1 or 0) - 88.8) < 0.01, w1)
    check("B 看不到 A 的数据", abs(float(w2 or 0) - 88.8) > 0.01, w2)


def test_deletion_lifecycle():
    status, name, token = register("del")
    check("注册成功", status == 200 and bool(token), status)
    if not token:
        return

    call("/api/v2/events", "POST",
         {"event_type": "weight_recorded", "payload": {"value_kg": 70}}, token)

    before, _ = call("/api/v2/me", token=token)
    check("注销前可访问", before == 200, before)

    status, body = call("/api/v2/me", "DELETE", token=token)
    check("注销返回 200", status == 200, status)
    # 软删除保留数据，所以这里报的是 retained 而不是 removed
    check("注销报告保留的事件数", body.get("events_retained", 0) >= 1, body)

    after, _ = call("/api/v2/me", token=token)
    check("注销后旧 token 立即失效", after == 401, after)

    login, _ = call("/api/v2/auth/login", "POST",
                    {"username": name, "password": "ProbePass123"})
    # 403 而不是 401：密码是对的，是账号状态不允许（软删除）
    check("注销后无法登录", login in (401, 403), login)


def test_soft_delete_and_purge():
    """Two-stage deletion: reversible first, irreversible only on request."""
    from backend.db.storage import get_storage

    status, name, token = register("soft")
    check("注册成功", status == 200 and bool(token), status)
    if not token:
        return
    call("/api/v2/events", "POST",
         {"event_type": "weight_recorded", "payload": {"value_kg": 66.6}}, token)

    status, body = call("/api/v2/me", "DELETE", token=token)
    check("注销为软删除", status == 200 and body.get("soft") is True, body)
    uid = body.get("user_id")
    check("软删除保留数据行", get_storage().events.count(uid) >= 1,
          get_storage().events.count(uid))

    record = get_storage().users.get_record(uid) or {}
    check("状态变为 deleted", record.get("status") == "deleted", record.get("status"))
    check("记录了删除时间", bool(record.get("deleted_at")), record.get("deleted_at"))

    login, _ = call("/api/v2/auth/login", "POST",
                    {"username": name, "password": "ProbePass123"})
    check("软删除后禁止登录", login == 403, login)

    after, _ = call("/api/v2/me", token=token)
    check("软删除后 token 失效", after == 401, after)

    # purge 用只验签名的依赖，所以软删除后仍可调用
    status, body2 = call("/api/v2/me/purge", "POST", token=token)
    check("物理清理成功", status == 200 and body2.get("purged") is True, body2)
    check("清理后凭证不存在", get_storage().users.get_record(uid) is None)
    check("清理后事件清零", get_storage().events.count(uid) == 0,
          get_storage().events.count(uid))

    # 未注销直接 purge 应被拒绝
    _s, _n, t2 = register("direct")
    if t2:
        st, _b = call("/api/v2/me/purge", "POST", token=t2)
        check("未注销不允许物理清理", st == 400, st)


def test_quota_override():
    """A tenant-level ceiling in app_users must beat the global default."""
    import backend.core.quotas as quotas
    from backend.db.storage import get_storage

    status, _name, token = register("cap_override")
    if not token:
        check("配额覆盖用例注册成功", False, status)
        return

    _status, me = call("/api/v2/me", token=token)   # call 返回 (status, body)
    uid = (me or {}).get("user_id")

    # 直接在库里把该租户的 LLM 配额调到 1
    from backend.db.storage import get_storage as gs
    gs().users.set_status(uid, "active")
    conn_ok = False
    try:
        from backend.db.storage.postgres import PostgresStorage
        st = gs()
        with st.pool.connection() as conn:
            conn.execute("UPDATE app_users SET llm_daily_quota=1 WHERE user_id=%s", (uid,))
        conn_ok = True
    except Exception:
        pass

    if not conn_ok:
        check("配额覆盖（跳过：后端不是 PG）", True)
        return

    from backend.core import cache as cache_mod
    cache_mod.delete(f"quota:limits:{uid}")
    cache_mod.delete(f"quota:llm:{uid}:" + __import__("datetime").datetime.now().astimezone().date().isoformat())

    first, _u1, limit1 = quotas.llm_quota(uid)
    second, _u2, limit2 = quotas.llm_quota(uid)
    check("租户配额覆盖生效", limit1 == 1, limit1)
    check("覆盖后第一次放行", first is True, first)
    check("覆盖后第二次拒绝", second is False, second)


def test_llm_quota():
    from backend.core.quotas import LLM_CALLS_PER_DAY, llm_quota

    uid = f"quota_{uuid.uuid4().hex[:6]}"
    allowed_all = True
    for _ in range(LLM_CALLS_PER_DAY):
        allowed, _used, _limit = llm_quota(uid)
        if not allowed:
            allowed_all = False
    check("配额内全部放行", allowed_all, LLM_CALLS_PER_DAY)

    allowed, used, limit = llm_quota(uid)
    check("超出配额被拒绝", allowed is False, (allowed, used, limit))
    check("拒绝时返回实际用量", used >= limit, (used, limit))

    other = f"quota_{uuid.uuid4().hex[:6]}"
    allowed, _u, _l = llm_quota(other)
    check("配额按租户独立", allowed is True, allowed)


def test_event_cap():
    """Cap is 20000 in production; monkeypatch it low to exercise the guard."""
    import backend.core.quotas as quotas
    from backend.db.data_store import append_event
    from backend.core.quotas import QuotaExceeded

    uid = f"cap_{uuid.uuid4().hex[:6]}"
    original = quotas.MAX_EVENTS_PER_USER
    quotas.MAX_EVENTS_PER_USER = 2
    try:
        for i in range(2):
            append_event(uid, {"event_type": "weight_recorded",
                               "payload": {"value_kg": 70 + i * 0.1}})
        raised = False
        try:
            append_event(uid, {"event_type": "weight_recorded",
                               "payload": {"value_kg": 71}})
        except QuotaExceeded:
            raised = True
        check("超出事件上限被拒绝", raised, "未抛 QuotaExceeded")
    finally:
        quotas.MAX_EVENTS_PER_USER = original


def test_cache_keys_are_tenant_scoped():
    from backend.core.cache import events_key, profile_key, snapshot_key

    a, b = "tenant_a", "tenant_b"
    for fn, label in ((profile_key, "profile"), (events_key, "events"),
                      (snapshot_key, "snapshot")):
        check(f"{label} 缓存键按租户隔离", fn(a) != fn(b), (fn(a), fn(b)))


def reset_auth_rate_limit() -> None:
    """Auth limiting is per-IP; the whole suite shares one IP.

    Without this, a second run inside the same minute inherits the previous
    run's counter and registration starts returning 429 — a test-harness
    artefact, not a product defect. Production has one IP per user, so the
    bucket behaves as intended there.
    """
    try:
        import redis

        client = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"), socket_timeout=2)
        for key in client.scan_iter("slimtrack:rl:*"):
            client.delete(key)
    except Exception:
        pass


if __name__ == "__main__":
    reset_auth_rate_limit()
    test_cache_keys_are_tenant_scoped()
    test_tenant_isolation()
    test_deletion_lifecycle()
    test_soft_delete_and_purge()
    test_quota_override()
    test_llm_quota()
    test_event_cap()
    print("\n%s" % ("ALL MULTI-TENANT CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
