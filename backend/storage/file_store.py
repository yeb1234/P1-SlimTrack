"""File-based backend: preserves the original JSON + SQLite behaviour."""

import json
import os
import sqlite3
import threading
from datetime import datetime
from typing import Optional

from .base import (
    ConversationRepository, EventRepository, NutritionRepository, ProfileRepository,
    SleepRepository, StorageBackend, UserRepository,
)
from .defaults import DEFAULT_PROFILE

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILES_DIR = os.path.join(BACKEND_DIR, "profiles")
EVENTS_DIR = os.path.join(BACKEND_DIR, "data_api", "events")
NUTRITION_DIR = os.path.join(BACKEND_DIR, "nutrition_logs")
SLEEP_DIR = os.path.join(BACKEND_DIR, "sleep_logs")
CONVERSATIONS_DIR = os.path.join(BACKEND_DIR, "data_api", "conversations")
AUTH_DIR = os.path.join(BACKEND_DIR, "auth_db")
AUTH_DB = os.path.join(AUTH_DIR, "users.sqlite3")

for _d in (PROFILES_DIR, EVENTS_DIR, NUTRITION_DIR, SLEEP_DIR, CONVERSATIONS_DIR, AUTH_DIR):
    os.makedirs(_d, exist_ok=True)

# Serialises read-modify-write inside one process. The file backend is kept
# only for migrations and offline use; production runs on Postgres.
_LOCK = threading.RLock()


class FileProfileRepository(ProfileRepository):
    def _path(self, user_id: str) -> str:
        return os.path.join(PROFILES_DIR, f"{user_id}.json")

    def delete(self, user_id: str) -> None:
        with _LOCK:
            try:
                os.remove(self._path(user_id))
            except FileNotFoundError:
                pass

    def get(self, user_id: str) -> dict:
        path = self._path(user_id)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                existing = json.load(f)
            merged = {**DEFAULT_PROFILE, **existing}
            merged.setdefault("created_at", datetime.now().isoformat())
            return merged
        return {**DEFAULT_PROFILE, "created_at": datetime.now().isoformat()}

    def merge(self, user_id: str, patch: dict) -> dict:
        with _LOCK:
            existing = self.get(user_id)
            existing.update(patch)
            existing["updated_at"] = datetime.now().isoformat()
            tmp = self._path(user_id) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(existing, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._path(user_id))   # atomic on same volume
            return existing


class FileEventRepository(EventRepository):
    def _path(self, user_id: str) -> str:
        return os.path.join(EVENTS_DIR, f"{user_id}.json")

    def read(self, user_id: str) -> list[dict]:
        path = self._path(user_id)
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def count(self, user_id: str) -> int:
        return len(self._read_all(user_id))

    def append(self, user_id: str, event: dict) -> dict:
        with _LOCK:
            events = self.read(user_id)
            events.append(event)
            self.replace(user_id, events)
            return event

    def append_many(self, user_id: str, events: list[dict]) -> list[dict]:
        if not events:
            return []
        with _LOCK:
            existing = self.read(user_id)
            existing.extend(events)
            self.replace(user_id, existing)
        return events

    def replace(self, user_id: str, events: list[dict]) -> None:
        with _LOCK:
            tmp = self._path(user_id) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(events, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._path(user_id))


class _FileDailyLogRepository:
    """Shared append/filter logic for nutrition & sleep log files."""

    directory = ""

    def _path(self, user_id: str) -> str:
        return os.path.join(self.directory, f"{user_id}.json")

    def _read_all(self, user_id: str) -> list[dict]:
        path = self._path(user_id)
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError:
                return []      # corrupted file: don't crash the request
        return data if isinstance(data, list) else []

    def append(self, user_id: str, entry: dict) -> dict:
        with _LOCK:
            logs = self._read_all(user_id)
            logs.append(entry)
            tmp = self._path(user_id) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(logs, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._path(user_id))
        return entry

    def list_by_date(self, user_id: str, date: str) -> list[dict]:
        return [l for l in self._read_all(user_id) if l.get("date") == date]

    def clear(self, user_id: str) -> None:
        with _LOCK:
            try:
                os.remove(self._path(user_id))
            except FileNotFoundError:
                pass


class FileNutritionRepository(_FileDailyLogRepository, NutritionRepository):
    directory = NUTRITION_DIR


class FileSleepRepository(_FileDailyLogRepository, SleepRepository):
    directory = SLEEP_DIR


class FileConversationRepository(ConversationRepository):
    def _path(self, user_id: str) -> str:
        return os.path.join(CONVERSATIONS_DIR, f"{user_id}.json")

    def _read(self, user_id: str) -> list[dict]:
        path = self._path(user_id)
        if not os.path.exists(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

    def _write(self, user_id: str, rows: list[dict]) -> None:
        tmp = self._path(user_id) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self._path(user_id))

    def append(self, user_id: str, role: str, content: str, keep: int = 60) -> dict:
        entry = {"role": role, "content": content,
                 "time": datetime.now().isoformat()}
        with _LOCK:
            rows = self._read(user_id)
            rows.append(entry)
            self._write(user_id, rows[-keep:] if keep else rows)
        return entry

    def append_many(self, user_id: str, messages: list[dict], keep: int = 60) -> None:
        if not messages:
            return
        with _LOCK:
            rows = self._read(user_id)
            rows.extend(messages)
            self._write(user_id, rows[-keep:] if keep else rows)

    def list_recent(self, user_id: str, limit: int = 20) -> list[dict]:
        rows = self._read(user_id)
        return rows[-limit:] if limit else rows

    def clear(self, user_id: str) -> None:
        with _LOCK:
            try:
                os.remove(self._path(user_id))
            except FileNotFoundError:
                pass


class FileUserRepository(UserRepository):
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(AUTH_DB)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
        """)
        # SQLite has no ADD COLUMN IF NOT EXISTS; the failure is the check.
        # This backend is legacy (migration only), so paying it per connect is fine.
        for column, ddl in (
            ("status", "TEXT NOT NULL DEFAULT 'active'"),
            ("deleted_at", "TEXT"),
            ("last_seen_at", "TEXT"),
            ("event_quota", "INTEGER"),
            ("llm_daily_quota", "INTEGER"),
        ):
            try:
                conn.execute(f"ALTER TABLE users ADD COLUMN {column} {ddl}")
            except sqlite3.OperationalError:
                pass
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tenant_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                action TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '{}',
                at TEXT NOT NULL
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_audit_user_time ON tenant_audit (user_id, at DESC)"
        )
        return conn

    _ADMIN_FIELDS = {"status", "event_quota", "llm_daily_quota"}

    def touch(self, user_id: str) -> None:
        with _LOCK:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE users SET last_seen_at=? WHERE user_id=?",
                    (datetime.now().isoformat(timespec="seconds"), user_id),
                )
                conn.commit()
            finally:
                conn.close()

    def list_tenants(self, limit: int = 50, offset: int = 0,
                     status: Optional[str] = None) -> list[dict]:
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        try:
            sql = "SELECT user_id, username, status, created_at, last_seen_at, event_quota, llm_daily_quota FROM users"
            params: list = []
            if status:
                sql += " WHERE status=?"
                params.append(status)
            sql += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
            params.extend([int(limit), int(offset)])
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()
        return [dict(r) for r in rows]

    def update_tenant(self, user_id: str, fields: dict) -> None:
        clean = {k: v for k, v in (fields or {}).items() if k in self._ADMIN_FIELDS}
        if not clean:
            return
        assignments = ", ".join(f"{k}=?" for k in clean)
        values = list(clean.values()) + [user_id]
        with _LOCK:
            conn = self._connect()
            try:
                conn.execute(f"UPDATE users SET {assignments} WHERE user_id=?", tuple(values))
                conn.commit()
            finally:
                conn.close()

    def recent_audit(self, user_id: str, limit: int = 20) -> list[dict]:
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                "SELECT action, detail, at FROM tenant_audit WHERE user_id=? ORDER BY at DESC LIMIT ?",
                (user_id, int(limit)),
            ).fetchall()
        finally:
            conn.close()
        out = []
        for r in rows:
            item = dict(r)
            try:
                item["detail"] = json.loads(item.get("detail") or "{}")
            except Exception:
                item["detail"] = {}
            out.append(item)
        return out

    def get_record(self, user_id: str) -> Optional[dict]:
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        finally:
            conn.close()
        return dict(row) if row else None

    def set_status(self, user_id: str, status: str) -> None:
        with _LOCK:
            conn = self._connect()
            try:
                if status == "deleted":
                    conn.execute(
                        "UPDATE users SET status=?, deleted_at=? WHERE user_id=?",
                        (status, datetime.now().isoformat(timespec="seconds"), user_id),
                    )
                else:
                    conn.execute(
                        "UPDATE users SET status=?, deleted_at=NULL WHERE user_id=?",
                        (status, user_id),
                    )
                conn.commit()
            finally:
                conn.close()

    def purge(self, user_id: str) -> None:
        self.delete_user(user_id)

    def record_audit(self, user_id: str, action: str, detail: dict) -> None:
        with _LOCK:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO tenant_audit (user_id, action, detail, at) VALUES (?,?,?,?)",
                    (user_id, action, json.dumps(detail or {}, ensure_ascii=False),
                     datetime.now().isoformat(timespec="seconds")),
                )
                conn.commit()
            finally:
                conn.close()

    def exists(self, user_id: str) -> bool:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT 1 FROM users WHERE user_id=? AND status='active' LIMIT 1", (user_id,)
            ).fetchone()
        finally:
            conn.close()
        return row is not None

    def delete_user(self, user_id: str) -> None:
        with _LOCK:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM users WHERE user_id=?", (user_id,))
                conn.commit()
            finally:
                conn.close()

    def create_user(self, username: str, password_hash: str, salt: str) -> str:
        import secrets
        import time
        user_id = "u_" + secrets.token_hex(8)
        created_at = int(time.time())
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO users (user_id, username, salt, password_hash, created_at) VALUES (?,?,?,?,?)",
                    (user_id, username, salt, password_hash, created_at),
                )
        except sqlite3.IntegrityError:
            raise ValueError("username already exists")
        return user_id

    def get_credential(self, username: str) -> Optional[tuple[str, str, str]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT user_id, salt, password_hash FROM users WHERE username=?", (username,)
            ).fetchone()
        return row if row else None

    def list_users(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT user_id, username, created_at FROM users ORDER BY created_at"
            ).fetchall()
        return [{"user_id": r[0], "username": r[1], "created_at": r[2]} for r in rows]


class FileStorage(StorageBackend):
    name = "file"

    def __init__(self):
        self._profiles = FileProfileRepository()
        self._events = FileEventRepository()
        self._users = FileUserRepository()
        self._nutrition = FileNutritionRepository()
        self._sleep = FileSleepRepository()
        self._conversations = FileConversationRepository()

    @property
    def profiles(self) -> ProfileRepository:
        return self._profiles

    @property
    def events(self) -> EventRepository:
        return self._events

    @property
    def users(self) -> UserRepository:
        return self._users

    @property
    def conversations(self) -> ConversationRepository:
        return self._conversations

    @property
    def nutrition(self) -> NutritionRepository:
        return self._nutrition

    @property
    def sleep(self) -> SleepRepository:
        return self._sleep
