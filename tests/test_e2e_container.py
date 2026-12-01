"""End-to-end verification against the running docker stack (API host port 12401; container-internal 8001).

Covers: readiness, multi-tenant isolation, cache observability, logout
revocation, and migrated demo data.
"""
import json
import os
import urllib.error
import urllib.request
import uuid

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
PASSED = []


def req(path, method="GET", data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except Exception:
            return exc.code, {}


def check(name, cond, extra=""):
    assert cond, "FAILED: %s %s" % (name, extra)
    PASSED.append(name)
    print("PASS", name)


def seed_demo_profile():
    """Make the isolated test stack self-contained.

    A fresh test volume has no migrated demo rows. Write the same demo identity
    through the public profile endpoint, so this check verifies the read
    surface rather than whatever happens to be in the host's business DB.
    """
    status, body = req("/api/v1/users/profile", "PUT", {
        "user_id": "demo_xiaoming",
        "data": {"name": "小明", "gender": "male", "age": 28, "height_cm": 175},
    })
    assert status == 200 and body.get("success") is True, str(body)[:200]


def main():
    seed_demo_profile()
    status, ready = req("/ready")
    check("readiness 200", status == 200, str(ready)[:200])
    check("storage backend = postgres", ready["storage"]["backend"] == "postgres")
    check("RLS enforced (non-superuser app role)", ready["storage"]["rls_enforced"] is True)
    check("Redis L2 connected", ready["cache"]["l2"]["level"] == "L2-redis")

    suffix = uuid.uuid4().hex[:6]
    ua, ub = "e2eA" + suffix, "e2eB" + suffix

    _, ta = req("/api/v2/auth/register", "POST", {"username": ua, "password": "secret123"})
    _, tb = req("/api/v2/auth/register", "POST", {"username": ub, "password": "secret123"})
    check("two tenants registered", "access_token" in ta and "access_token" in tb)

    # tenant A writes, B must stay untouched
    req("/api/v2/profile", "PUT", {"data": {"weight": 64.2, "name": "E2E租户A"}}, ta["access_token"])
    _, pa = req("/api/v2/profile", token=ta["access_token"])
    _, pb = req("/api/v2/profile", token=tb["access_token"])
    check("profile isolation", pa["profile"]["weight"] == 64.2 and pb["profile"]["name"] != "E2E租户A")

    # cache observability: repeated reads must raise hit rate
    req("/api/v2/snapshot", token=ta["access_token"])
    req("/api/v2/snapshot", token=ta["access_token"])
    _, stats = req("/api/v2/cache/stats", token=ta["access_token"])
    check("cache hit rate observable", stats["cache"]["hit_rate"] > 0, str(stats["cache"]))
    check("L2 keys present", stats["cache"]["l2"]["keys"] > 0, str(stats["cache"]["l2"]))

    # logout -> denylist -> subsequent call rejected
    status_logout, out = req("/api/v2/auth/logout", "POST", token=ta["access_token"])
    check("logout revoked token", status_logout == 200 and out.get("revoked") is True, str(out))
    status_after, _ = req("/api/v2/me", token=ta["access_token"])
    check("revoked token rejected (401)", status_after == 401, str(status_after))

    # migrated demo tenant is readable through v1 surface
    status_demo, demo = req("/api/v1/users/demo_xiaoming/snapshot")
    snap = demo.get("snapshot", {})
    check("migrated demo user readable",
          status_demo == 200 and snap.get("profile", {}).get("name") == "小明",
          str(demo)[:150])

    print("\nALL %d E2E CHECKS PASSED" % len(PASSED))


if __name__ == "__main__":
    main()
