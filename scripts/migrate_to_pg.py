"""One-off migration: file backend (JSON + SQLite) -> PostgreSQL.

Usage:
    DATABASE_URL=postgresql://slimtrack:slimtrack@localhost:5433/slimtrack \
        python scripts/migrate_to_pg.py

Idempotent: uses upserts / delete-then-insert, safe to re-run.
"""

import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.storage.file_store import (  # noqa: E402
    FileStorage, PROFILES_DIR, EVENTS_DIR, AUTH_DB,
)
from backend.storage.postgres import PostgresStorage  # noqa: E402


def migrate_profiles(src, dst) -> int:
    count = 0
    for fname in os.listdir(PROFILES_DIR):
        if not fname.endswith(".json"):
            continue
        user_id = fname[:-5]
        dst.profiles.save(user_id, src.profiles.get(user_id))
        count += 1
        print("  profile:", user_id)
    return count


def migrate_events(src, dst) -> int:
    count = 0
    for fname in os.listdir(EVENTS_DIR):
        if not fname.endswith(".json"):
            continue
        user_id = fname[:-5]
        events = src.events.read(user_id)
        if events:
            dst.events.replace(user_id, events)
            count += len(events)
            print("  events:", user_id, len(events))
    return count


def migrate_users(dst) -> int:
    if not os.path.exists(AUTH_DB):
        return 0
    conn = sqlite3.connect(AUTH_DB)
    rows = conn.execute(
        "SELECT user_id, username, salt, password_hash, created_at FROM users"
    ).fetchall()
    conn.close()
    with dst.pool.connection() as pg:
        for user_id, username, salt, pw_hash, created_at in rows:
            pg.execute(
                """INSERT INTO app_users (user_id, username, salt, password_hash, created_at)
                   VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT (user_id) DO NOTHING""",
                (user_id, username, salt, pw_hash, created_at),
            )
            print("  user:", username)
    return len(rows)


def main():
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        print("ERROR: set DATABASE_URL first")
        sys.exit(1)
    src = FileStorage()
    dst = PostgresStorage(dsn)
    print("Migrating to", dsn)
    print("-- profiles --"); np = migrate_profiles(src, dst)
    print("-- events --");   ne = migrate_events(src, dst)
    print("-- users --");    nu = migrate_users(dst)
    print("\nDone. profiles=%d events=%d users=%d" % (np, ne, nu))


if __name__ == "__main__":
    main()
