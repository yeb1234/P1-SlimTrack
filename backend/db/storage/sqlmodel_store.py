"""SQLModel-backed repositories.

Replaces the hand-written psycopg repositories. The public interfaces in
storage/base.py are unchanged, so nothing above this layer had to move.

Two decisions worth knowing:

1. **RLS.** Every tenant transaction runs
   `set_config('app.current_user_id', uid, true)` before touching a table.
   SET LOCAL does not accept bind parameters, so it goes through set_config()
   inside an explicit transaction. The `true` makes it transaction-scoped, so it
   cannot leak onto the next request that borrows the connection.

2. **Not everything is ORM.** `profile.merge` stays raw SQL: one
   `INSERT ... ON CONFLICT DO UPDATE SET data = data || $1`. Expressing jsonb
   concatenation through the ORM type system costs more than it explains. The
   rest is ORM, which is where it earns keep — typed rows instead of manual
   dict mapping.
"""

import json
from contextlib import contextmanager
from datetime import date as date_cls
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: F401
from sqlmodel import Session, create_engine

from backend.core.config import DB_POOL_MAX, DB_POOL_TIMEOUT, DATABASE_ADMIN_URL, DATABASE_URL
from .base import (
    AuditEntry, ConversationRepository, EventRepository, NutritionRepository,
    ProfileRepository, SleepRepository, StorageBackend, TenantRecord,
    TenantSummary, UserRepository,
)
from .defaults import DEFAULT_PROFILE
from .models import (
    AppUser, ConversationMessage, HealthEvent, NutritionLog, SleepLog,
    TenantAudit, UserProfile,
)


def _make_engine(dsn: str):
    # psycopg 3 lives behind the custom driver name; plain postgresql:// would
    # make SQLAlchemy look for psycopg2.
    return create_engine(
        dsn.replace("postgresql://", "postgresql+psycopg://"),
        pool_size=DB_POOL_MAX,
        max_overflow=5,
        pool_timeout=DB_POOL_TIMEOUT,
        pool_pre_ping=True,
    )


class SqlModelStorage(StorageBackend):
    name = "postgres"

    def __init__(self):
        # Same bootstrap as before: run migrations, then role + grants. Kept in
        # postgres.py so there is one implementation of that sequence.
        from .postgres import PostgresStorage

        PostgresStorage._bootstrap(DATABASE_ADMIN_URL)
        self.engine = _make_engine(DATABASE_URL)
        self._profiles = SmProfileRepository(self)
        self._events = SmEventRepository(self)
        self._nutrition = SmNutritionRepository(self)
        self._sleep = SmSleepRepository(self)
        self._conversations = SmConversationRepository(self)
        self._users = SmUserRepository(self)

    # ---- session helpers ----

    @contextmanager
    def tenant(self, user_id: str):
        """Session scoped to one tenant. Required for every RLS-protected table."""
        with Session(self.engine, expire_on_commit=False) as session:
            with session.begin():
                session.execute(
                    text("SELECT set_config('app.current_user_id', :uid, true)"),
                    {"uid": user_id},
                )
                yield session

    @contextmanager
    def plain(self):
        """Session without a tenant GUC — app_users and tenant_audit have no RLS."""
        with Session(self.engine, expire_on_commit=False) as session:
            with session.begin():
                yield session

    # ---- repositories ----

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

    def health(self) -> dict:
        try:
            with self.engine.connect() as conn:
                row = conn.execute(text(
                    "SELECT current_user AS usr, "
                    "(SELECT usesuper FROM pg_user WHERE usename=current_user) AS su"
                )).fetchone()
            user, is_super = (row[0], row[1]) if row else ("", True)
            return {
                "backend": self.name,
                "status": "ok",
                "db_user": user,
                "superuser": is_super,
                # The app role must NOT be a superuser, otherwise RLS is bypassed.
                "rls_enforced": not is_super,
                "pool_size": self.engine.pool.size(),
            }
        except Exception as exc:
            return {"backend": self.name, "status": "error", "error": str(exc)}


# ─────────────────────────── profiles ───────────────────────────

class SmProfileRepository(ProfileRepository):
    def __init__(self, store: SqlModelStorage):
        self.store = store

    def _with_defaults(self, data: Optional[dict]) -> dict:
        merged = {**DEFAULT_PROFILE, **(data or {})}
        merged.setdefault("created_at", datetime.now().isoformat())
        return merged

    def get(self, user_id: str) -> dict:
        with self.store.tenant(user_id) as s:
            row = s.get(UserProfile, user_id)
            # Extract inside the session: after it closes the instance detaches
            # and any attribute access raises DetachedInstanceError.
            data = dict(row.data) if row else None
        return self._with_defaults(data)

    def delete(self, user_id: str) -> None:
        with self.store.tenant(user_id) as s:
            s.execute(delete(UserProfile).where(UserProfile.user_id == user_id))

    # save() is inherited from ProfileRepository, which aliases it to merge().
    # Implementing it as a full overwrite silently changed partial updates into
    # whole-profile replacements.

    def merge(self, user_id: str, patch: dict) -> dict:
        """Atomic partial update: `data || patch` in one statement.

        get() -> mutate -> save() in Python would lose concurrent updates; each
        writer would write back its own stale snapshot.
        """
        patch = {k: v for k, v in patch.items() if k != "user_id"}
        full = {**DEFAULT_PROFILE, **patch}     # only used on first insert
        with self.store.tenant(user_id) as s:
            row = s.execute(
                text(
                    """INSERT INTO user_profiles (user_id, data, updated_at)
                       VALUES (:uid, CAST(:full AS jsonb), now())
                       ON CONFLICT (user_id) DO UPDATE
                         SET data = user_profiles.data || CAST(:patch AS jsonb),
                             updated_at = now()
                       RETURNING data"""
                ),
                {"uid": user_id, "full": json.dumps(full), "patch": json.dumps(patch)},
            ).fetchone()
        return row[0] if row else full

# ─────────────────────────── events ───────────────────────────

class SmEventRepository(EventRepository):
    def __init__(self, store: SqlModelStorage):
        self.store = store

    @staticmethod
    def _dict(r: HealthEvent) -> dict:
        return {
            "event_id": r.event_id,
            "user_id": r.user_id,
            "event_type": r.event_type,
            "event_time": r.event_time,
            "source": r.source,
            "payload": r.payload or {},
            "confidence": r.confidence,
            "warnings": r.warnings,
            "created_at": r.created_at,
        }

    def read(self, user_id: str) -> list[dict]:
        with self.store.tenant(user_id) as s:
            rows = s.scalars(
                select(HealthEvent)
                .where(HealthEvent.user_id == user_id)
                .order_by(HealthEvent.created_at, HealthEvent.event_time)
            ).all()
            return [self._dict(r) for r in rows]

    def count(self, user_id: str) -> int:
        with self.store.tenant(user_id) as s:
            return s.scalar(
                select(func.count())
                .select_from(HealthEvent)
                .where(HealthEvent.user_id == user_id)
            ) or 0

    def append(self, user_id: str, event: dict) -> dict:
        obj = HealthEvent(**event)
        with self.store.tenant(user_id) as s:
            s.add(obj)
            s.flush()
            data = self._dict(obj)
        return data

    def append_many(self, user_id: str, events: list[dict]) -> list[dict]:
        if not events:
            return []
        objs = [HealthEvent(**e) for e in events]
        with self.store.tenant(user_id) as s:
            s.add_all(objs)
            s.flush()
            data = [self._dict(o) for o in objs]
        return data

    def replace(self, user_id: str, events: list[dict]) -> None:
        with self.store.tenant(user_id) as s:
            s.execute(delete(HealthEvent).where(HealthEvent.user_id == user_id))
            if events:
                s.add_all([HealthEvent(**e) for e in events])


# ─────────────────── nutrition / sleep (daily logs) ───────────────────

def _as_date(value) -> date_cls:
    """Normalise to a date object.

    The callers pass ISO strings. Without this, SQLAlchemy binds the parameter
    as VARCHAR and Postgres rejects `date = character varying`.
    """
    if isinstance(value, date_cls):
        return value
    return date_cls.fromisoformat(str(value))


class _SmDailyLog:
    model = None

    def __init__(self, store: SqlModelStorage):
        self.store = store

    def _shape(self, row) -> dict:
        out = {
            "date": row.log_date.isoformat(),
            "time": row.created_at.isoformat() if row.created_at else "",
        }
        # 各表自有字段
        for name in ("meal_type", "foods", "water_ml", "notes",
                     "sleep_hours", "quality", "bed_time", "wake_time"):
            if hasattr(row, name) and getattr(row, name) is not None:
                out[name] = getattr(row, name)
        return out

    def list_by_date(self, user_id: str, date: str) -> list[dict]:
        with self.store.tenant(user_id) as s:
            rows = s.scalars(
                select(self.model)
                .where(self.model.user_id == user_id,
                       self.model.log_date == _as_date(date))
                .order_by(self.model.created_at)
            ).all()
            return [self._shape(r) for r in rows]

    def list_range(self, user_id: str, start_date: str, end_date: str) -> list[dict]:
        with self.store.tenant(user_id) as s:
            rows = s.scalars(
                select(self.model)
                .where(self.model.user_id == user_id,
                       self.model.log_date >= _as_date(start_date),
                       self.model.log_date <= _as_date(end_date))
                .order_by(self.model.log_date, self.model.created_at)
            ).all()
            return [self._shape(r) for r in rows]

    def clear(self, user_id: str) -> None:
        with self.store.tenant(user_id) as s:
            s.execute(delete(self.model).where(self.model.user_id == user_id))


class SmNutritionRepository(_SmDailyLog, NutritionRepository):
    model = NutritionLog

    def append(self, user_id: str, entry: dict) -> dict:
        obj = NutritionLog(
            user_id=user_id,
            log_date=_as_date(entry["date"]),
            meal_type=entry["meal_type"],
            foods=entry.get("foods") or [],
            water_ml=int(entry.get("water_ml") or 0),
            notes=entry.get("notes", ""),
        )
        with self.store.tenant(user_id) as s:
            s.add(obj)
            s.flush()
            s.refresh(obj)
            data = self._shape(obj)
        return data


class SmSleepRepository(_SmDailyLog, SleepRepository):
    model = SleepLog

    def append(self, user_id: str, entry: dict) -> dict:
        obj = SleepLog(
            user_id=user_id,
            log_date=_as_date(entry["date"]),
            sleep_hours=float(entry["sleep_hours"]),
            quality=entry.get("quality", ""),
            bed_time=entry.get("bed_time", ""),
            wake_time=entry.get("wake_time", ""),
            notes=entry.get("notes", ""),
        )
        with self.store.tenant(user_id) as s:
            s.add(obj)
            s.flush()
            s.refresh(obj)
            data = self._shape(obj)
        return data


# ─────────────────────────── conversations ───────────────────────────

class SmConversationRepository(ConversationRepository):
    def __init__(self, store: SqlModelStorage):
        self.store = store

    @staticmethod
    def _shape(row: ConversationMessage) -> dict:
        return {
            "role": row.role,
            "content": row.content,
            "time": row.created_at.isoformat() if row.created_at else "",
        }

    @staticmethod
    def _trim(session: Session, user_id: str, keep: int) -> None:
        if keep <= 0:
            return
        # Delete everything at or below the id of the keep-th newest row. When no
        # such row exists the subquery is NULL and `id <= NULL` removes nothing.
        cutoff = (
            select(ConversationMessage.id)
            .where(ConversationMessage.user_id == user_id)
            .order_by(ConversationMessage.id.desc())
            .offset(keep)
            .limit(1)
            .scalar_subquery()
        )
        session.execute(
            delete(ConversationMessage).where(
                ConversationMessage.user_id == user_id,
                ConversationMessage.id <= cutoff,
            )
        )

    def append(self, user_id: str, role: str, content: str, keep: int = 60) -> dict:
        with self.store.tenant(user_id) as s:
            obj = ConversationMessage(user_id=user_id, role=role, content=content)
            s.add(obj)
            s.flush()
            self._trim(s, user_id, keep)
            s.refresh(obj)
            data = self._shape(obj)
        return data

    def append_many(self, user_id: str, messages: list[dict], keep: int = 60) -> None:
        if not messages:
            return
        with self.store.tenant(user_id) as s:
            s.add_all([
                ConversationMessage(user_id=user_id, role=m["role"], content=m["content"])
                for m in messages
            ])
            s.flush()
            self._trim(s, user_id, keep)

    def list_recent(self, user_id: str, limit: int = 20) -> list[dict]:
        with self.store.tenant(user_id) as s:
            rows = s.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.user_id == user_id)
                .order_by(ConversationMessage.id.desc())
                .limit(limit)
            ).all()
            return [self._shape(r) for r in reversed(rows)]

    def clear(self, user_id: str) -> None:
        with self.store.tenant(user_id) as s:
            s.execute(delete(ConversationMessage).where(ConversationMessage.user_id == user_id))


# ─────────────────────────── users ───────────────────────────

class SmUserRepository(UserRepository):
    _ADMIN_FIELDS = {"status", "event_quota", "llm_daily_quota"}

    def __init__(self, store: SqlModelStorage):
        self.store = store

    @staticmethod
    def _record(row: AppUser) -> TenantRecord:
        return {
            "user_id": row.user_id,
            "username": row.username,
            "status": row.status,
            "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
            "last_seen_at": row.last_seen_at.isoformat() if row.last_seen_at else None,
            "event_quota": row.event_quota,
            "llm_daily_quota": row.llm_daily_quota,
            "created_at": row.created_at,
        }

    def create_user(self, username: str, password_hash: str, salt: str) -> str:
        import secrets
        import time as _time

        from sqlalchemy.exc import IntegrityError

        user_id = "u_" + secrets.token_hex(8)
        try:
            with self.store.plain() as s:
                s.add(AppUser(user_id=user_id, username=username, salt=salt,
                              password_hash=password_hash, created_at=int(_time.time())))
        except IntegrityError as exc:
            # auth.create_user only catches ValueError; the ORM raises
            # IntegrityError, which would otherwise surface as a 500.
            if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                raise ValueError("username already exists") from exc
            raise
        return user_id

    def get_credential(self, username: str) -> Optional[tuple[str, str, str]]:
        with self.store.plain() as s:
            row = s.scalars(select(AppUser).where(AppUser.username == username)).first()
        return (row.user_id, row.salt, row.password_hash) if row else None

    def list_users(self) -> list[dict]:
        with self.store.plain() as s:
            rows = s.scalars(select(AppUser).order_by(AppUser.created_at)).all()
            return [{"user_id": r.user_id, "username": r.username, "created_at": r.created_at}
                    for r in rows]

    def get_record(self, user_id: str) -> Optional[TenantRecord]:
        with self.store.plain() as s:
            row = s.get(AppUser, user_id)
            return self._record(row) if row else None

    def set_status(self, user_id: str, status: str) -> None:
        with self.store.plain() as s:
            row = s.get(AppUser, user_id)
            if not row:
                return
            row.status = status
            row.deleted_at = datetime.now(timezone.utc) if status == "deleted" else None
            s.add(row)

    def purge(self, user_id: str) -> None:
        with self.store.plain() as s:
            s.execute(delete(AppUser).where(AppUser.user_id == user_id))

    def delete_user(self, user_id: str) -> None:
        self.purge(user_id)

    def exists(self, user_id: str) -> bool:
        # Only active tenants count: a soft-deleted account must not pass the
        # token check in current_user_id.
        with self.store.plain() as s:
            row = s.scalars(
                select(AppUser.user_id).where(
                    AppUser.user_id == user_id, AppUser.status == "active"
                )
            ).first()
        return row is not None

    def touch(self, user_id: str) -> None:
        with self.store.plain() as s:
            row = s.get(AppUser, user_id)
            if row:
                row.last_seen_at = datetime.now(timezone.utc)
                s.add(row)

    def list_tenants(self, limit: int = 50, offset: int = 0,
                     status: Optional[str] = None) -> list[TenantSummary]:
        stmt = select(AppUser)
        if status:
            stmt = stmt.where(AppUser.status == status)
        stmt = stmt.order_by(AppUser.created_at.desc()).offset(offset).limit(limit)
        with self.store.plain() as s:
            rows = s.scalars(stmt).all()
            return [
                {
                    "user_id": r.user_id, "username": r.username, "status": r.status,
                    "created_at": r.created_at,
                    "last_seen_at": r.last_seen_at.isoformat() if r.last_seen_at else None,
                    "event_quota": r.event_quota, "llm_daily_quota": r.llm_daily_quota,
                }
                for r in rows
            ]

    def update_tenant(self, user_id: str, fields: dict) -> None:
        clean = {k: v for k, v in (fields or {}).items() if k in self._ADMIN_FIELDS}
        if not clean:
            return
        with self.store.plain() as s:
            row = s.get(AppUser, user_id)
            if not row:
                return
            for key, value in clean.items():
                setattr(row, key, value)
            s.add(row)

    def record_audit(self, user_id: str, action: str, detail: dict) -> None:
        with self.store.plain() as s:
            s.add(TenantAudit(user_id=user_id, action=action, detail=detail or {}))

    def recent_audit(self, user_id: str, limit: int = 20) -> list[AuditEntry]:
        with self.store.plain() as s:
            rows = s.scalars(
                select(TenantAudit)
                .where(TenantAudit.user_id == user_id)
                .order_by(TenantAudit.at.desc(), TenantAudit.id.desc())
                .limit(limit)
            ).all()
            return [
                {"action": r.action, "detail": r.detail or {},
                 "at": r.at.isoformat() if r.at else ""}
                for r in rows
            ]
