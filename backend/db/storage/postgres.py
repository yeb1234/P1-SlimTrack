"""PostgreSQL 存储后端：生产级，面试友好。

设计要点：
- Repository 模式：和文件后端同一套接口，调用方零改动。
- 档案/事件 payload 用 JSONB，配 GIN 索引支持 JSON 查询。
- 行级安全（RLS）做纵深防御：即使某个查询忘了 user_id 过滤，
  也读不到别的租户的行。
- 通过 psycopg_pool 做连接池。
- 所有标识都由服务端生成；租户 key 按事务设置。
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
    AuditEntry, ConversationRepository, EventRepository, NutritionRepository,
    ProfileRepository, SleepRepository, StorageBackend, TenantRecord,
    TenantSummary, UserRepository,
)
from .defaults import DEFAULT_PROFILE
from backend.core.config import (
    APP_DB_PASSWORD, APP_DB_ROLE, DATABASE_ADMIN_URL, DATABASE_URL,
    DB_POOL_MAX, DB_POOL_MIN, DB_POOL_TIMEOUT,
)

# RLS 会被超级用户和 BYPASSRLS 角色绕过。所以应用用
# 专用的最小权限角色连接；owner 角色只用来跑 DDL。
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
-- Prompts/copy are global configuration: the app only reads the active row;
-- contentctl (admin DSN) owns inserts, publishing and rollbacks.
GRANT SELECT ON content_versions TO {role};
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role};
-- tenant_audit.id is BIGSERIAL: the app role needs the sequence or inserts fail
GRANT USAGE, SELECT ON SEQUENCE tenant_audit_id_seq TO {role};
"""


class _BaseRepo:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    @contextmanager
    def tenant(self, user_id: str):
        """为本事务固定租户，确保 RLS 始终生效。"""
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
        """原子局部更新：一条语句里做 `data || patch`。

        在 Python 里 get() -> 修改 -> save() 会丢并发更新
        （每个写入者都会把自己那份过期快照写回去）。
        """
        patch = {k: v for k, v in patch.items() if k != "user_id"}
        full = {**DEFAULT_PROFILE, **patch}      # 仅首次插入时使用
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
        """整批一次往返（executemany，单事务）。"""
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

    def list_range(self, user_id: str, start_date: str, end_date: str) -> list[dict]:
        with self.tenant(user_id) as conn:
            rows = conn.execute(
                f"""SELECT * FROM {self.table}
                    WHERE user_id=%s AND log_date BETWEEN %s AND %s
                    ORDER BY log_date, created_at""",
                (user_id, start_date, end_date),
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
        # 删除比最新 `keep` 行更旧的所有数据。如果 OFFSET keep 处
        # 没有行，子查询为 NULL，比较不会删任何东西。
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
        return [self._shape(r) for r in reversed(rows)]   # 从旧到新

    def clear(self, user_id: str) -> None:
        with self.tenant(user_id) as conn:
            conn.execute("DELETE FROM conversation_messages WHERE user_id=%s", (user_id,))


class PostgresUserRepository(UserRepository):
    """身份查询是全局的（按用户名登录），所以这里不用 RLS。"""

    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    # 管理员可修改的列。用白名单，而不是把调用方输入拼进 f-string
    # ——这是管理员输入唯一能到达 SQL 的地方。
    _ADMIN_FIELDS = {"status", "event_quota", "llm_daily_quota"}

    def touch(self, user_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "UPDATE app_users SET last_seen_at=now() WHERE user_id=%s", (user_id,)
            )

    def list_tenants(self, limit: int = 50, offset: int = 0,
                     status: Optional[str] = None) -> list[TenantSummary]:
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

    def recent_audit(self, user_id: str, limit: int = 20) -> list[AuditEntry]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                """SELECT action, detail, at FROM tenant_audit
                   WHERE user_id=%s ORDER BY at DESC LIMIT %s""",
                (user_id, int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_record(self, user_id: str) -> Optional[TenantRecord]:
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
        # 只统计活跃租户：软删除账号不能通过
        # current_user_id 里的 token 校验。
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
            timeout=DB_POOL_TIMEOUT,     # 快速失败，别无限排队
            open=True,
            kwargs={"row_factory": dict_row},
        )

    @staticmethod
    def _bootstrap(admin_dsn: str, attempts: int = 15) -> None:
        """DDL 用 owner 角色跑；应用角色只拿 DML 权限。

        线性退避重试，保证冷启动 `docker compose up`（应用比 Postgres 完成
        initdb 更早）也能收敛，而不是反复崩溃重启。
        """
        last_error = None
        for i in range(attempts):
            try:
                # 先测连通性：迁移在连接失败时会重试，
                # 这样“Postgres 还没起来”的路径和以前保持一致。
                with psycopg.connect(admin_dsn, autocommit=True) as conn:
                    conn.execute("SELECT 1")

                # Schema 现在由 Alembic 管理（backend/migrations/versions）。
                # 加了 advisory lock，N 个 worker 会收敛而不是死锁。
                from backend.db.migrations import upgrade_to_head
                upgrade_to_head(admin_dsn, attempts=1)

                # 角色和授权放在建表之后；它们属于运维配置，
                # 不是 schema 历史，所以不放进迁移。
                with psycopg.connect(admin_dsn, autocommit=True) as conn:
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
