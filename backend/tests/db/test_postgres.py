"""Postgres backend integration test against a live PG instance.

Run with: DATABASE_URL=postgresql://... python backend/tests/db/test_postgres.py
"""
import os
import sys
import uuid

sys.path.insert(0, ".")

from backend.db.storage.postgres import PostgresStorage
from backend.db.profiles import get_profile, save_profile
from backend.db.data_store import build_user_snapshot, append_event, read_events
from backend.core import auth

PASSED = []


def check(name, cond):
    assert cond, "FAILED: " + name
    PASSED.append(name)
    print("PASS", name)


def main():
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        print("SKIP: DATABASE_URL not set")
        return
    store = PostgresStorage(dsn)
    check("storage name = postgres", store.name == "postgres")
    check("health ok", store.health()["status"] == "ok")

    a = "pg_" + uuid.uuid4().hex[:8]
    b = "pg_" + uuid.uuid4().hex[:8]

    # profile CRUD through abstraction (config STORAGE_BACKEND must=postgres)
    save_profile(a, {"name": "PG用户A", "weight": 70.0})
    save_profile(b, {"name": "PG用户B", "weight": 90.0})
    check("profile read A", get_profile(a)["name"] == "PG用户A")
    check("tenant isolation profile", get_profile(b)["name"] == "PG用户B")

    # events
    append_event(a, {"event_type": "weight_recorded", "payload": {"value_kg": 69.5}})
    check("event persisted to PG", len(read_events(a)) == 1)
    check("snapshot reflects event", build_user_snapshot(a)["body_state"]["current_weight_kg"] == 69.5)

    # RLS: raw SQL query pinned to A must not see B's rows
    with store.pool.connection() as conn:
        conn.execute("SELECT set_config('app.current_user_id', %s, true)", (a,))
        rows = conn.execute("SELECT user_id FROM health_events").fetchall()
    check("RLS filters cross-tenant rows", all(r["user_id"] == a for r in rows))

    # identity via PG
    uname = "pg_" + uuid.uuid4().hex[:8]
    uid, token = auth.create_user(uname, "secret123")
    check("auth register via PG", auth.verify_token(token) == uid)
    check("auth login via PG", auth.authenticate(uname, "secret123") is not None)

    # JSONB index exists
    with store.pool.connection() as conn:
        idx = conn.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename='health_events'"
        ).fetchall()
    check("JSONB + composite indexes present", len(idx) >= 3)

    print("\nALL %d PG CHECKS PASSED" % len(PASSED))


if __name__ == "__main__":
    main()
