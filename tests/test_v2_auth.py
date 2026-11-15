"""End-to-end tests for v2 multi-tenant auth & isolation.

Run: python -m pytest tests/test_v2_auth.py -q
Or:  python tests/test_v2_auth.py
"""

import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)


def _uname(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def test_register_login_me():
    u = _uname("alice")
    r = client.post("/api/v2/auth/register", json={"username": u, "password": "secret123"})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    user_id = r.json()["user_id"]
    assert user_id.startswith("u_")

    me = client.get("/api/v2/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["username"] == u

    # wrong password -> 401
    bad = client.post("/api/v2/auth/login", json={"username": u, "password": "wrong"})
    assert bad.status_code == 401


def test_no_token_rejected():
    r = client.get("/api/v2/snapshot")
    assert r.status_code == 401


def test_tenant_isolation():
    """Core: two tenants cannot see each other's data."""
    ua, ub = _uname("tenantA"), _uname("tenantB")
    ta = client.post("/api/v2/auth/register", json={"username": ua, "password": "secret123"}).json()
    tb = client.post("/api/v2/auth/register", json={"username": ub, "password": "secret123"}).json()
    ha = {"Authorization": f"Bearer {ta['access_token']}"}
    hb = {"Authorization": f"Bearer {tb['access_token']}"}

    # A updates its weight; B must be unaffected.
    client.put("/api/v2/profile", headers=ha, json={"data": {"weight": 61.5, "name": "租户A"}})
    pa = client.get("/api/v2/profile", headers=ha).json()["profile"]
    pb = client.get("/api/v2/profile", headers=hb).json()["profile"]
    assert pa["weight"] == 61.5, pa
    assert pa["name"] == "租户A"
    assert pb["name"] != "租户A", f"B saw A's data: {pb['name']}"

    # Even if A tries to pass B's user_id in the body, it is ignored.
    r = client.post("/api/v2/events", headers=ha, json={
        "event_type": "weight_recorded",
        "user_id": tb["user_id"],  # malicious: try to write into B (extra field, ignored)
        "payload": {"value_kg": 999},
    })
    assert r.status_code == 200
    assert r.json()["event"]["user_id"] == ta["user_id"]

    a_events = client.get("/api/v2/events", headers=ha).json()["events"]
    b_events = client.get("/api/v2/events", headers=hb).json()["events"]
    assert all(e["user_id"] == ta["user_id"] for e in a_events)
    assert all(e["user_id"] == tb["user_id"] for e in b_events)
    assert not any(e["payload"].get("value_kg") == 999 for e in b_events)


def test_tampered_token_rejected():
    r = client.get("/api/v2/me", headers={"Authorization": "Bearer abc.def.ghi"})
    assert r.status_code == 401


if __name__ == "__main__":
    test_register_login_me()
    print("PASS register/login/me")
    test_no_token_rejected()
    print("PASS no-token rejected")
    test_tenant_isolation()
    print("PASS tenant isolation")
    test_tampered_token_rejected()
    print("PASS tampered token rejected")
    print("\nALL TESTS PASSED")
