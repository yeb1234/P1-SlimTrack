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

from .base import (
    ConversationRepository, EventRepository, NutritionRepository, ProfileRepository,
    SleepRepository, StorageBackend, UserRepository,
)
from .defaults import DEFAULT_PROFILE
from ..config import (
    APP_DB_PASSWORD, APP_DB_ROLE, DATABASE_ADMIN_URL, DATABASE_URL,
    DB_POOL_MAX, DB_POOL_MIN, DB_POOL_TIMEOUT,
)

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
-- Timeline reads are WHERE user_id = ... ORDER BY event_time DESC with no
-- event_type predicate. B-tree cannot use event_time for ordering when the
-- middle column of idx_events_user_type is unconstrained, so the planner fell
-- back to a bitmap scan + sort. This two-column index removes the sort.
-- (On a large live table: CREATE INDEX CONCURRENTLY outside bootstrap.)
CREATE INDEX IF NOT EXISTS idx_events_user_time ON health_events (user_id, event_time DESC);
CREATE INDEX IF NOT EXISTS idx_events_payload ON health_events USING GIN (payload);

CREATE TABLE IF NOT EXISTS nutrition_logs (
    id         BIGSERIAL PRIMARY KEY,
    user_id    TEXT NOT NULL,
    log_date   DATE NOT NULL,
    meal_type  TEXT NOT NULL,
    foods      JSONB NOT NULL DEFAULT '[]',
    water_ml   INTEGER NOT NULL DEFAULT 0,
    notes      TEXT DEFAULT '',
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_nutrition_user_date ON nutrition_logs (user_id, log_date DESC);

CREATE TABLE IF NOT EXISTS sleep_logs (
    id          BIGSERIAL PRIMARY KEY,
    user_id     TEXT NOT NULL,
    log_date    DATE NOT NULL,
    sleep_hours REAL NOT NULL CHECK (sleep_hours > 0 AND sleep_hours <= 24),
    quality     TEXT DEFAULT '',
    bed_time    TEXT DEFAULT '',
    wake_time   TEXT DEFAULT '',
    notes       TEXT DEFAULT '',
    created_at  TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_sleep_user_date ON sleep_logs (user_id, log_date DESC);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id         BIGSERIAL PRIMARY KEY,
    user_id    TEXT NOT NULL,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_conversation_user ON conversation_messages (user_id, id DESC);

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
ALTER TABLE nutrition_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE sleep_logs     ENABLE ROW LEVEL SECURITY;
ALTER TABLE nutrition_logs FORCE ROW LEVEL SECURITY;
ALTER TABLE sleep_logs     FORCE ROW LEVEL SECURITY;
ALTER TABLE conversation_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation_messages FORCE ROW LEVEL SECURITY;
-- ── 租户生命周期与按租户配额（小型多用户场景）─────────────────────
-- 这些信息原先全是 Python 常量：所有租户共用一套上限、删除是物理删除、
-- 没有地方记录"谁在什么时候被删了"。挪进表里之后单个租户可以单独调整，
-- 删除可追溯、可恢复。ADD COLUMN IF NOT EXISTS 让这段可以每次启动重跑。
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'active';
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ;
-- NULL = 用全局默认；非 NULL = 该租户单独覆盖
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS event_quota INTEGER;
ALTER TABLE app_users ADD COLUMN IF NOT EXISTS llm_daily_quota INTEGER;

-- 管理后台与清理任务都按 status 过滤（'deleted' 的账号等着被物理清理）
CREATE INDEX IF NOT EXISTS idx_users_status ON app_users (status);

-- 租户审计：注册 / 登录失败 / 注销 / 物理清理 / 配额超限
CREATE TABLE IF NOT EXISTS tenant_audit (
    id      BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL,
    action  TEXT NOT NULL,
    detail  JSONB NOT NULL DEFAULT '{}',
    at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_audit_user_time ON tenant_audit (user_id, at DESC);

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
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename='nutrition_logs' AND policyname='tenant_isolation_nutrition') THEN
    CREATE POLICY tenant_isolation_nutrition ON nutrition_logs
      USING (user_id = current_setting('app.current_user_id', true));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename='sleep_logs' AND policyname='tenant_isolation_sleep') THEN
    CREATE POLICY tenant_isolation_sleep ON sleep_logs
      USING (user_id = current_setting('app.current_user_id', true));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename='conversation_messages' AND policyname='tenant_isolation_conversation') THEN
    CREATE POLICY tenant_isolation_conversation ON conversation_messages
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
GRANT SELECT, INSERT, UPDATE, DELETE ON
    user_profiles, health_events, app_users, nutrition_logs, sleep_logs,
    conversation_messages, tenant_audit TO {role};
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role};
-- tenant_audit.id is BIGSERIAL: the app role needs the sequence or inserts fail
GRANT USAGE, SELECT ON SEQUENCE tenant_audit_id_seq TO {role};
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
    def delete(self, user_id: str) -> None:
        with self.tenant(user_id) as conn:
            conn.execute("DELETE FROM user_profiles WHERE user_id=%s", (user_id,))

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

    def merge(self, user_id: str, patch: dict) -> dict:
        """Atomic partial update: `data || patch` in one statement.

        Doing get() -> mutate -> save() in Python would lose concurrent
        updates (each writer would write back its own stale snapshot).
        """
        patch = {k: v for k, v in patch.items() if k != "user_id"}
        full = {**DEFAULT_PROFILE, **patch}      # only used on first insert
        with self.tenant(user_id) as conn:
            row = conn.execute(
                """INSERT INTO user_profiles (user_id, data, updated_at)
                   VALUES (%s, %s, now())
                   ON CONFLICT (user_id) DO UPDATE
                     SET data = user_profiles.data || %s::jsonb,
                         updated_at = now()
                   RETURNING data""",
                (user_id, Json(full), Json(patch)),
            ).fetchone()
        return row["data"]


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

    def count(self, user_id: str) -> int:
        with self.tenant(user_id) as conn:
            row = conn.execute(
                "SELECT count(*) AS n FROM health_events WHERE user_id=%s", (user_id,)
            ).fetchone()
        return int(row["n"]) if row else 0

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

    def append_many(self, user_id: str, events: list[dict]) -> list[dict]:
        """One round trip for the whole batch (executemany, single transaction)."""
        if not events:
            return []
        rows = [
            (
                e["event_id"], user_id, e["event_type"], e["event_time"],
                e.get("source"), Json(e.get("payload", {})), e.get("confidence"),
                Json(e.get("warnings", [])) if e.get("warnings") is not None else None,
                e["created_at"],
            )
            for e in events
        ]
        with self.tenant(user_id) as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO health_events
                       (event_id, user_id, event_type, event_time, source, payload, confidence, warnings, created_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    rows,
                )
        return events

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


class _PostgresDailyLogRepository(_BaseRepo):
    table = ""

    def _shape(self, row: dict) -> dict:
        out = dict(row)
        out["date"] = out.pop("log_date").isoformat()
        created = out.get("created_at")
        out["time"] = created.isoformat() if created else ""
        out.pop("created_at", None)
        out.pop("id", None)
        return out

    def list_by_date(self, user_id: str, date: str) -> list[dict]:
        with self.tenant(user_id) as conn:
            rows = conn.execute(
                f"""SELECT * FROM {self.table}
                    WHERE user_id=%s AND log_date=%s ORDER BY created_at""",
                (user_id, date),
            ).fetchall()
        return [self._shape(r) for r in rows]

    def clear(self, user_id: str) -> None:
        with self.tenant(user_id) as conn:
            conn.execute(f"DELETE FROM {self.table} WHERE user_id=%s", (user_id,))


class PostgresNutritionRepository(_PostgresDailyLogRepository, NutritionRepository):
    table = "nutrition_logs"

    def append(self, user_id: str, entry: dict) -> dict:
        with self.tenant(user_id) as conn:
            row = conn.execute(
                """INSERT INTO nutrition_logs (user_id, log_date, meal_type, foods, water_ml, notes)
                   VALUES (%s,%s,%s,%s,%s,%s)
                   RETURNING *""",
                (user_id, entry["date"], entry["meal_type"],
                 Json(entry.get("foods") or []), int(entry.get("water_ml") or 0),
                 entry.get("notes", "")),
            ).fetchone()
        return self._shape(row)


class PostgresSleepRepository(_PostgresDailyLogRepository, SleepRepository):
    table = "sleep_logs"

    def append(self, user_id: str, entry: dict) -> dict:
        with self.tenant(user_id) as conn:
            row = conn.execute(
                """INSERT INTO sleep_logs
                   (user_id, log_date, sleep_hours, quality, bed_time, wake_time, notes)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   RETURNING *""",
                (user_id, entry["date"], float(entry["sleep_hours"]),
                 entry.get("quality", ""), entry.get("bed_time", ""),
                 entry.get("wake_time", ""), entry.get("notes", "")),
            ).fetchone()
        return self._shape(row)


class PostgresConversationRepository(_BaseRepo, ConversationRepository):
    @staticmethod
    def _shape(row: dict) -> dict:
        created = row.get("created_at")
        return {
            "role": row["role"],
            "content": row["content"],
            "time": created.isoformat() if created else "",
        }

    @staticmethod
    def _trim(conn, user_id: str, keep: int) -> None:
        if keep <= 0:
            return
        # Drop everything older than the newest `keep` rows. If there is no row
        # at OFFSET keep the subquery is NULL and the comparison removes nothing.
        conn.execute(
            """DELETE FROM conversation_messages
               WHERE user_id=%s AND id <= (
                   SELECT id FROM conversation_messages
                   WHERE user_id=%s ORDER BY id DESC OFFSET %s LIMIT 1
               )""",
            (user_id, user_id, keep),
        )

    def append(self, user_id: str, role: str, content: str, keep: int = 60) -> dict:
        with self.tenant(user_id) as conn:
            row = conn.execute(
                """INSERT INTO conversation_messages (user_id, role, content)
                   VALUES (%s,%s,%s)
                   RETURNING role, content, created_at""",
                (user_id, role, content),
            ).fetchone()
            self._trim(conn, user_id, keep)
        return self._shape(row)

    def append_many(self, user_id: str, messages: list[dict], keep: int = 60) -> None:
        if not messages:
            return
        rows = [
            (user_id, str(m.get("role") or "user"), str(m.get("content") or ""))
            for m in messages
        ]
        with self.tenant(user_id) as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """INSERT INTO conversation_messages (user_id, role, content)
                       VALUES (%s,%s,%s)""",
                    rows,
                )
            self._trim(conn, user_id, keep)

    def list_recent(self, user_id: str, limit: int = 20) -> list[dict]:
        with self.tenant(user_id) as conn:
            rows = conn.execute(
                """SELECT role, content, created_at FROM conversation_messages
                   WHERE user_id=%s ORDER BY id DESC LIMIT %s""",
                (user_id, max(1, int(limit))),
            ).fetchall()
        return [self._shape(r) for r in reversed(rows)]   # oldest -> newest

    def clear(self, user_id: str) -> None:
        with self.tenant(user_id) as conn:
            conn.execute("DELETE FROM conversation_messages WHERE user_id=%s", (user_id,))


class PostgresUserRepository(UserRepository):
    """Identity lookup is global (login by username), so no RLS here."""

    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    # Columns an admin may change. Whitelist, not f-string interpolation of
    # caller input — this is the one place admin input reaches SQL.
    _ADMIN_FIELDS = {"status", "event_quota", "llm_daily_quota"}

    def touch(self, user_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "UPDATE app_users SET last_seen_at=now() WHERE user_id=%s", (user_id,)
            )

    def list_tenants(self, limit: int = 50, offset: int = 0,
                     status: Optional[str] = None) -> list[dict]:
        sql = """SELECT user_id, username, status, created_at, last_seen_at,
                        event_quota, llm_daily_quota
                 FROM app_users"""
        params: list = []
        if status:
            sql += " WHERE status=%s"
            params.append(status)
        sql += " ORDER BY created_at DESC LIMIT %s OFFSET %s"
        params.extend([int(limit), int(offset)])
        with self.pool.connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    def update_tenant(self, user_id: str, fields: dict) -> None:
        clean = {k: v for k, v in (fields or {}).items() if k in self._ADMIN_FIELDS}
        if not clean:
            return
        assignments = ", ".join(f"{k}=%s" for k in clean)
        values = list(clean.values()) + [user_id]
        with self.pool.connection() as conn:
            conn.execute(f"UPDATE app_users SET {assignments} WHERE user_id=%s", tuple(values))

    def recent_audit(self, user_id: str, limit: int = 20) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT action, detail, at FROM tenant_audit
                   WHERE user_id=%s ORDER BY at DESC LIMIT %s""",
                (user_id, int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_record(self, user_id: str) -> Optional[dict]:
        with self.pool.connection() as conn:
            row = conn.execute(
                """SELECT user_id, username, status, deleted_at, last_seen_at,
                          event_quota, llm_daily_quota, created_at
                   FROM app_users WHERE user_id=%s""",
                (user_id,),
            ).fetchone()
        return dict(row) if row else None

    def set_status(self, user_id: str, status: str) -> None:
        with self.pool.connection() as conn:
            if status == "deleted":
                conn.execute(
                    "UPDATE app_users SET status=%s, deleted_at=now() WHERE user_id=%s",
                    (status, user_id),
                )
            else:
                conn.execute(
                    "UPDATE app_users SET status=%s, deleted_at=NULL WHERE user_id=%s",
                    (status, user_id),
                )

    def purge(self, user_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM app_users WHERE user_id=%s", (user_id,))

    def record_audit(self, user_id: str, action: str, detail: dict) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO tenant_audit (user_id, action, detail) VALUES (%s, %s, %s)",
                (user_id, action, Json(detail or {})),
            )

    def exists(self, user_id: str) -> bool:
        # Only active tenants count: a soft-deleted account must not pass the
        # token check in current_user_id.
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM app_users WHERE user_id=%s AND status='active' LIMIT 1",
                (user_id,),
            ).fetchone()
        return row is not None

    def delete_user(self, user_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM app_users WHERE user_id=%s", (user_id,))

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
            dsn,
            min_size=DB_POOL_MIN,
            max_size=DB_POOL_MAX,
            timeout=DB_POOL_TIMEOUT,     # fail fast instead of queueing forever
            open=True,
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

    @property
    def conversations(self) -> ConversationRepository:
        return PostgresConversationRepository(self.pool)

    @property
    def nutrition(self) -> NutritionRepository:
        return PostgresNutritionRepository(self.pool)

    @property
    def sleep(self) -> SleepRepository:
        return PostgresSleepRepository(self.pool)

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
