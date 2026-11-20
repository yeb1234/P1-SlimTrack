"""Registration hands out a blank profile; default-profile key sets do not drift.

Two guards for the 2026-11-16 data-governance line:

1. A freshly registered tenant gets a blank profile — no demo-person name, body
   stats or prefilled preference/history lists.
2. ``DEFAULT_PROFILE`` (code constant) and the PG ``default`` row keep the same
   key set, so the two defaults cannot silently drift again.

The HTTP target comes from ``SLIMTRACK_BASE_URL`` (no hardcoded port in code;
default ``http://127.0.0.1:12401`` matches the other v2 suites). The drift check
connects through ``DATABASE_ADMIN_URL``; a fresh empty test DB has no
``default`` baseline row, so the test seeds one from the constant before
comparing. Against a populated business DB the existing row is compared
as-is and never overwritten.

Run:
    SLIMTRACK_BASE_URL=http://127.0.0.1:12401 python tests/test_registration_blank.py
    python -m pytest tests/test_registration_blank.py -q
"""
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.storage.defaults import DEFAULT_PROFILE, blank_profile

# Demo-person values that must never land on a new account.
DEMO_VALUES = {176, 78.6, 72.0, 68.1, "陈明"}
LIST_FIELDS = (
    "exercise_preferences", "product_preferences", "food_dislikes",
    "food_likes", "allergies", "dietary_restrictions", "conversation_history",
)

BASE_URL = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401").rstrip("/")


def _request(method: str, path: str, token: str | None = None,
             body: dict | None = None):
    """Real-HTTP call. Returns (status, payload dict)."""
    url = BASE_URL + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def _register():
    username = "blank_" + uuid.uuid4().hex[:8]
    status, payload = _request(
        "POST", "/api/v2/auth/register",
        body={"username": username, "password": "secret123"},
    )
    assert status == 200, f"register failed: {status} {payload}"
    return payload["access_token"], payload["user_id"]


def test_register_gets_blank_profile():
    token, _uid = _register()

    status, payload = _request("GET", "/api/v2/profile", token=token)
    assert status == 200, f"profile fetch failed: {status} {payload}"
    profile = payload["profile"]

    # Key set matches the skeleton; nothing demo-specific leaked in.
    assert set(profile.keys()) == set(DEFAULT_PROFILE), list(profile.keys())
    assert "陈明" not in str(profile.get("name", ""))
    assert profile.get("name") in ("", None)

    for field in ("height", "weight", "goal_weight"):
        assert profile.get(field) not in DEMO_VALUES, f"{field}={profile.get(field)}"

    for field in LIST_FIELDS:
        assert profile.get(field) == [], f"{field} not empty: {profile.get(field)}"

    # The blank factory itself must be clean (defence in depth for the test).
    blank = blank_profile()
    assert "陈明" not in str(blank["name"])
    for field in ("height", "weight", "goal_weight"):
        assert blank[field] not in DEMO_VALUES


def test_default_profile_keys_match_pg():
    """Constant and PG ``default`` row share the same key set (anti-drift)."""
    import psycopg

    dsn = os.getenv("DATABASE_ADMIN_URL")
    if not dsn:
        from backend.config import DATABASE_ADMIN_URL as dsn
    assert dsn, "DATABASE_ADMIN_URL not configured"

    with psycopg.connect(dsn, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM user_profiles WHERE user_id = 'default'"
        ).fetchone()
        if not exists:
            # Fresh isolated test DB: seed the baseline row from the constant so
            # the comparison has something to read. Existing rows are untouched.
            conn.execute(
                "INSERT INTO user_profiles (user_id, data, created_at, updated_at) "
                "VALUES ('default', %s::jsonb, now(), now())",
                (json.dumps(DEFAULT_PROFILE, ensure_ascii=False),),
            )
        pg_keys = {
            row[0]
            for row in conn.execute(
                "SELECT jsonb_object_keys(data) FROM user_profiles "
                "WHERE user_id = 'default'"
            )
        }

    assert pg_keys, "PG default row missing"
    assert set(DEFAULT_PROFILE) == pg_keys, (
        f"drift: missing in PG={sorted(set(DEFAULT_PROFILE) - pg_keys)}, "
        f"extra in PG={sorted(pg_keys - set(DEFAULT_PROFILE))}"
    )


def main():
    test_register_gets_blank_profile()
    test_default_profile_keys_match_pg()
    print("\nALL REGISTRATION-BLANK CHECKS PASSED")


if __name__ == "__main__":
    main()
