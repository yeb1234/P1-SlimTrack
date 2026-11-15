"""PostgreSQL backend — production grade, interview-friendly.

Design highlights:
- Repository pattern: same interfaces as the file backend, zero caller changes.
- JSONB for flexible profile/event payloads with GIN indexes for JSON queries.
- Row Level Security (RLS) as defence-in-depth: even a bug that forgets the
  user_id filter cannot read another tenant's rows.
- Connection pooling via psycopg_pool.
- All identifiers come from the server; tenant key is set per transaction.
"""

import os
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Optional

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json
from psycopg_pool import ConnectionPool

from .base import EventRepository, ProfileRepository, StorageBackend, UserRepository
from .defaults import DEFAULT_PROFILE
from ..config import APP_DB_PASSWORD, APP_DB_ROLE, DATABASE_ADMIN_URL, DATABASE_URL

SCHEMA = """
CREATE TABLE IF NOT EXISTS user_profiles (
    user_id    TEXT PRIMARY KEY,
    data       JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_profiles_data ON user_profiles USING GIN (data);

CREATE TABLE IF NOT EXISTS health_events (
    event_id   TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    event_type TEXT NOT NULL,
    event_time TEXT NOT NULL,
    source     TEXT,
    payload    JSONB NOT NULL DEFAULT '{}',
    confidence DOUBLE PRECISION,
    warnings   JSONB,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_user_type ON health_events (user_id, event_type, event_time DESC);
CREATE INDEX IF NOT EXISTS idx_events_payload ON health_events USING GIN (payload);

CREATE TABLE IF NOT EXISTS app_users (
    user_id       TEXT PRIMARY KEY,
    username      TEXT UNIQUE NOT NULL,
    salt          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    BIGINT NOT NULL
);

ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE health_events  ENABLE ROW LEVEL SECURITY;
-- Table owners bypass RLS by default; FORCE makes it apply to the app's
-- owner connection too (defence-in-depth even if app uses the owner role).
ALTER TABLE user_profiles FORCE ROW LEVEL SECURITY;
ALTER TABLE health_events  FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename='user_profiles' AND policyname='tenant_isolation_profile') THEN
    CREATE POLICY tenant_isolation_profile ON user_profiles
      USING (user_id = current_setting('app.current_user_id', true));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename='health_events' AND policyname='tenant_isolation_events') THEN
    CREATE POLICY tenant_isolation_events ON health_events
      USING (user_id = current_setting('app.current_user_id', true));
  END IF;
END $$;
"""

# RLS is bypassed by superusers and BYPASSRLS roles. The app therefore connects
# with a dedicated least-privilege role; the owner role is only used to run DDL.
ROLE_SQL = """
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{role}') THEN
    EXECUTE 'CREATE ROLE {role} LOGIN PASSWORD ''{pw}'' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE';
  ELSE
    EXECUTE 'ALTER ROLE {role} WITH LOGIN PASSWORD ''{pw}'' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE';
  END IF;
END $$;
GRANT USAGE ON SCHEMA public TO {role};
GRANT SELECT, INSERT, UPDATE, DELETE ON user_profiles, health_events, app_users TO {role};
"""


class _BaseRepo:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    @contextmanager
    def tenant(self, user_id: str):
        """Pin the tenant for this transaction so RLS always applies."""
        with self.pool.connection() as conn:
            conn.execute("SELECT set_config('app.current_user_id', %s, true)", (user_id,))
            yield conn


class PostgresProfileRepository(_BaseRepo, ProfileRepository):
    def get(self, user_id: str) -> dict:
        with self.tenant(user_id) as conn:
            row = conn.execute(
                "SELECT data FROM user_profiles WHERE user_id=%s", (user_id,)
            ).fetchone()
        if row:
            merged = {**DEFAULT_PROFILE, **row["data"]}
            merged.setdefault("created_at", datetime.now().isoformat())
            return merged
        return {**DEFAULT_PROFILE, "created_at": datetime.now().isoformat()}

    def save(self, user_id: str, data: dict) -> dict:
        existing = self.get(user_id)
        existing.update(data)
        existing["updated_at"] = datetime.now().isoformat()
        with self.tenant(user_id) as conn:
            conn.execute(
                """INSERT INTO user_profiles (user_id, data, updated_at)
                   VALUES (%s, %s, now())
                   ON CONFLICT (user_id) DO UPDATE SET data=EXCLUDED.data, updated_at=now()""",
                (user_id, Json(existing)),
            )
        return existing


class PostgresEventRepository(_BaseRepo, EventRepository):
    def read(self, user_id: str) -> list[dict]:
        with self.tenant(user_id) as conn:
            rows = conn.execute(
                """SELECT event_id, user_id, event_type, event_time, source,
                          payload, confidence, warnings, created_at
                   FROM health_events WHERE user_id=%s ORDER BY created_at, event_time""",
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def append(self, user_id: str, event: dict) -> dict:
        with self.tenant(user_id) as conn:
            conn.execute(
                """INSERT INTO health_events
                   (event_id, user_id, event_type, event_time, source, payload, confidence, warnings, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    event["event_id"], user_id, event["event_type"], event["event_time"],
                    event.get("source"), Json(event.get("payload", {})), event.get("confidence"),
                    Json(event.get("warnings", [])) if event.get("warnings") is not None else None,
                    event["created_at"],
                ),
            )
        return event

    def replace(self, user_id: str, events: list[dict]) -> None:
        with self.tenant(user_id) as conn:
            conn.execute("DELETE FROM health_events WHERE user_id=%s", (user_id,))
            for e in events:
                conn.execute(
                    """INSERT INTO health_events
                       (event_id, user_id, event_type, event_time, source, payload, confidence, warnings, created_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        e["event_id"], user_id, e["event_type"], e["event_time"],
                        e.get("source"), Json(e.get("payload", {})), e.get("confidence"),
                        Json(e.get("warnings", [])) if e.get("warnings") is not None else None,
                        e["created_at"],
                    ),
                )


class PostgresUserRepository(UserRepository):
    """Identity lookup is global (login by username), so no RLS here."""

    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    def create_user(self, username: str, password_hash: str, salt: str) -> str:
        import secrets
        user_id = "u_" + secrets.token_hex(8)
        try:
            with self.pool.connection() as conn:
                conn.execute(
                    "INSERT INTO app_users (user_id, username, salt, password_hash, created_at) VALUES (%s,%s,%s,%s,%s)",
                    (user_id, username, salt, password_hash, int(datetime.now().timestamp())),
                )
        except Exception as exc:
            if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                raise ValueError("username already exists")
            raise
        return user_id

    def get_credential(self, username: str) -> Optional[tuple[str, str, str]]:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT user_id, salt, password_hash FROM app_users WHERE username=%s", (username,)
            ).fetchone()
        return (row["user_id"], row["salt"], row["password_hash"]) if row else None

    def list_users(self) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT user_id, username, created_at FROM app_users ORDER BY created_at"
            ).fetchall()
        return [{"user_id": r["user_id"], "username": r["username"], "created_at": r["created_at"]} for r in rows]


class PostgresStorage(StorageBackend):
    name = "postgres"

    def __init__(self, dsn: Optional[str] = None, admin_dsn: Optional[str] = None):
        dsn = dsn or DATABASE_URL
        admin_dsn = admin_dsn or DATABASE_ADMIN_URL
        self._bootstrap(admin_dsn)
        self.pool = ConnectionPool(
            dsn, min_size=1, max_size=10, open=True,
            kwargs={"row_factory": dict_row},
        )

    @staticmethod
    def _bootstrap(admin_dsn: str, attempts: int = 15) -> None:
        """DDL runs with the owner role; the app role only gets DML.

        Retries with linear backoff so a cold `docker compose up` (app starts
        before Postgres finishes initdb) still converges instead of crash-looping.
        """
        last_error = None
        for i in range(attempts):
            try:
                with psycopg.connect(admin_dsn, autocommit=True) as conn:
                    conn.execute(SCHEMA)
                    conn.execute(ROLE_SQL.format(role=APP_DB_ROLE, pw=APP_DB_PASSWORD))
                return
            except psycopg.OperationalError as exc:
                last_error = exc
                time.sleep(min(0.5 * (i + 1), 3.0))
        raise RuntimeError(f"Postgres not reachable after {attempts} attempts: {last_error}")

    @property
    def profiles(self) -> ProfileRepository:
        return PostgresProfileRepository(self.pool)

    @property
    def events(self) -> EventRepository:
        return PostgresEventRepository(self.pool)

    @property
    def users(self) -> UserRepository:
        return PostgresUserRepository(self.pool)

    def health(self) -> dict:
        try:
            with self.pool.connection() as conn:
                row = conn.execute(
                    "SELECT current_user AS usr, (SELECT usesuper FROM pg_user WHERE usename=current_user) AS su"
                ).fetchone()
            stats = self.pool.get_stats()
            return {
                "backend": self.name,
                "status": "ok",
                "db_user": row["usr"],
                "superuser": row["su"],
                "rls_enforced": not row["su"],
                "pool_size": stats.get("pool_size"),
            }
        except Exception as exc:
            return {"backend": self.name, "status": "error", "error": str(exc)}
