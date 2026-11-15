"""Security middleware tests: security headers + rate limiting."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)


def test_security_headers():
    r = client.get("/health")
    expected = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    }
    for k, v in expected.items():
        assert r.headers.get(k) == v, f"{k}: {r.headers.get(k)}"
    print("PASS security headers:", ", ".join(expected))


def test_auth_rate_limit():
    """Auth has its own budget; the request past it must return 429.

    Reads the limit from config instead of hardcoding 10 — the budget moved to
    30 and a fixed count silently turned this into a no-op assertion.
    """
    from backend.config import AUTH_RATE_LIMIT_PER_MINUTE

    statuses = []
    for _ in range(AUTH_RATE_LIMIT_PER_MINUTE + 2):
        r = client.post("/api/v2/auth/login", json={"username": "nobody", "password": "x"})
        statuses.append(r.status_code)
    assert 429 in statuses, f"no 429 observed: {statuses}"
    print("PASS auth rate limit triggered at request", statuses.index(429) + 1)


def test_health_not_rate_limited():
    for _ in range(20):
        assert client.get("/health").status_code == 200
    print("PASS /health exempt from rate limit")


if __name__ == "__main__":
    test_security_headers()
    test_auth_rate_limit()
    test_health_not_rate_limited()
    print("\nALL SECURITY TESTS PASSED")
