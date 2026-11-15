"""File-based backend: preserves the original JSON + SQLite behaviour."""

import json
import os
import sqlite3
from datetime import datetime
from typing import Optional

from .base import EventRepository, ProfileRepository, StorageBackend, UserRepository
from .defaults import DEFAULT_PROFILE

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILES_DIR = os.path.join(BACKEND_DIR, "profiles")
EVENTS_DIR = os.path.join(BACKEND_DIR, "data_api", "events")
AUTH_DIR = os.path.join(BACKEND_DIR, "auth_db")
AUTH_DB = os.path.join(AUTH_DIR, "users.sqlite3")

for _d in (PROFILES_DIR, EVENTS_DIR, AUTH_DIR):
    os.makedirs(_d, exist_ok=True)


class FileProfileRepository(ProfileRepository):
    def _path(self, user_id: str) -> str:
        return os.path.join(PROFILES_DIR, f"{user_id}.json")

    def get(self, user_id: str) -> dict:
        path = self._path(user_id)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                existing = json.load(f)
            merged = {**DEFAULT_PROFILE, **existing}
            merged.setdefault("created_at", datetime.now().isoformat())
            return merged
        return {**DEFAULT_PROFILE, "created_at": datetime.now().isoformat()}

    def save(self, user_id: str, data: dict) -> dict:
        existing = self.get(user_id)
        existing.update(data)
        existing["updated_at"] = datetime.now().isoformat()
        with open(self._path(user_id), "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)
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

    def append(self, user_id: str, event: dict) -> dict:
        events = self.read(user_id)
        events.append(event)
        self.replace(user_id, events)
        return event

    def replace(self, user_id: str, events: list[dict]) -> None:
        with open(self._path(user_id), "w", encoding="utf-8") as f:
            json.dump(events, f, ensure_ascii=False, indent=2)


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
        return conn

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

    @property
    def profiles(self) -> ProfileRepository:
        return self._profiles

    @property
    def events(self) -> EventRepository:
        return self._events

    @property
    def users(self) -> UserRepository:
        return self._users
