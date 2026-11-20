"""Admin surface: token gate, listing, quota changes, suspend/restore.

Disabled by default (503 without ADMIN_TOKEN) — the first check is that an
unconfigured install exposes nothing.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, ".")

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
ADMIN = os.getenv("ADMIN_TOKEN", "dev-admin-token")
FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def call(path, method="GET", data=None, admin=None, token=None):
    headers = {"Content-Type": "application/json"}
    if admin is not None:
        headers["X-Admin-Token"] = admin
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers=headers, method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except Exception:
            return exc.code, {}


def test_gate():
    status, _ = call("/api/v2/admin/tenants")
    check("缺令牌被拒", status in (401, 503), status)
    status, _ = call("/api/v2/admin/tenants", admin="definitely-wrong")
    check("错令牌被拒", status == 401, status)
    status, body = call("/api/v2/admin/tenants", admin=ADMIN)
    check("正确令牌可列出租户", status == 200 and "tenants" in body, status)


def make_tenant(prefix="adm"):
    name = f"{prefix}_{int(time.time() * 1000) % 1000000}"
    _s, body = call("/api/v2/auth/register", "POST",
                    {"username": name, "password": "ProbePass123"})
    return body.get("user_id"), name


def test_patch_and_restore():
    uid, name = make_tenant()
    check("测试租户创建成功", bool(uid), uid)
    if not uid:
        return

    status, body = call(f"/api/v2/admin/tenants/{uid}", admin=ADMIN)
    check("详情可读", status == 200 and body.get("tenant", {}).get("user_id") == uid, status)

    status, body = call(f"/api/v2/admin/tenants/{uid}", "PATCH",
                        {"llm_daily_quota": 7, "event_quota": 1234}, admin=ADMIN)
    check("配额可改", status == 200, status)
    _s, detail = call(f"/api/v2/admin/tenants/{uid}", admin=ADMIN)
    tenant = detail.get("tenant", {})
    check("配额已落库", tenant.get("llm_daily_quota") == 7, tenant.get("llm_daily_quota"))
    check("事件配额已落库", tenant.get("event_quota") == 1234, tenant.get("event_quota"))

    status, _ = call(f"/api/v2/admin/tenants/{uid}", "PATCH", {"status": "bogus"}, admin=ADMIN)
    check("非法状态被拒", status == 400, status)

    call(f"/api/v2/admin/tenants/{uid}", "PATCH", {"status": "suspended"}, admin=ADMIN)
    login, _ = call("/api/v2/auth/login", "POST",
                    {"username": name, "password": "ProbePass123"})
    check("停用后禁止登录", login == 403, login)

    status, _ = call(f"/api/v2/admin/tenants/{uid}/restore", "POST", admin=ADMIN)
    check("恢复接口可用", status == 200, status)
    login2, _ = call("/api/v2/auth/login", "POST",
                     {"username": name, "password": "ProbePass123"})
    check("恢复后可登录", login2 == 200, login2)

    _s, detail2 = call(f"/api/v2/admin/tenants/{uid}", admin=ADMIN)
    check("登录写入 last_seen_at", bool(detail2.get("tenant", {}).get("last_seen_at")),
          detail2.get("tenant", {}).get("last_seen_at"))

    audit_actions = [a.get("action") for a in (detail2.get("audit") or [])]
    check("审计记录了管理操作", "admin_update" in audit_actions, audit_actions)


def test_admin_purge():
    uid, _name = make_tenant("adm_purge")
    if not uid:
        check("purge 用例租户创建", False, "注册失败")
        return
    status, body = call(f"/api/v2/admin/tenants/{uid}/purge", "POST", admin=ADMIN)
    check("管理员可直接物理清理", status == 200 and body.get("purged") is True, body)
    status2, _ = call(f"/api/v2/admin/tenants/{uid}", admin=ADMIN)
    check("清理后详情 404", status2 == 404, status2)


def test_404():
    status, _ = call("/api/v2/admin/tenants/does_not_exist", admin=ADMIN)
    check("未知租户 404", status == 404, status)


if __name__ == "__main__":
    test_gate()
    test_patch_and_restore()
    test_admin_purge()
    test_404()
    print("\n%s" % ("ALL ADMIN CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
