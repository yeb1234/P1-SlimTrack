"""Multi-tenant behaviour: isolation, quotas, account deletion.

The isolation checks overlap with test_v2; the new ground here is the lifecycle
side — what happens when a tenant stops existing, and what stops one tenant from
consuming resources the others share.
"""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, ".")

BASE = "http://127.0.0.1:8001"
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
    check("注销报告删除的事件数", body.get("events_removed", 0) >= 1, body)

    after, _ = call("/api/v2/me", token=token)
    check("注销后旧 token 立即失效", after == 401, after)

    login, _ = call("/api/v2/auth/login", "POST",
                    {"username": name, "password": "ProbePass123"})
    check("注销后无法登录", login == 401, login)


def test_llm_quota():
    from backend.quotas import LLM_CALLS_PER_DAY, llm_quota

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
    import backend.quotas as quotas
    from backend.data_store import append_event
    from backend.quotas import QuotaExceeded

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
    from backend.cache import events_key, profile_key, snapshot_key

    a, b = "tenant_a", "tenant_b"
    for fn, label in ((profile_key, "profile"), (events_key, "events"),
                      (snapshot_key, "snapshot")):
        check(f"{label} 缓存键按租户隔离", fn(a) != fn(b), (fn(a), fn(b)))


if __name__ == "__main__":
    test_cache_keys_are_tenant_scoped()
    test_tenant_isolation()
    test_deletion_lifecycle()
    test_llm_quota()
    test_event_cap()
    print("\n%s" % ("ALL MULTI-TENANT CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
