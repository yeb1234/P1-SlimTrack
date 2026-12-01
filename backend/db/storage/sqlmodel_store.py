"""基于 SQLModel 的仓储实现。

替换手写的 psycopg 仓储。storage/base.py 的公开接口不变，所以这一层之上
没有任何代码需要移动。

两个值得知道的设计决定：

1. **RLS。** 每个租户事务在碰表之前都会执行
   `set_config('app.current_user_id', uid, true)`。SET LOCAL 不接受绑定参数，
   所以在显式事务里走 set_config()。`true` 让它只在事务内生效，不会泄漏到
   下一个借用该连接的请求。

2. **不是所有东西都上 ORM。** `profile.merge` 保留裸 SQL：一条
   `INSERT ... ON CONFLICT DO UPDATE SET data = data || $1`。用 ORM 类型系统
   表达 jsonb 拼接，解释成本高于收益。其余用 ORM，因为那里它确实划算——
   类型化行，而不是手动 dict 映射。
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
    # psycopg 3 藏在自定义驱动名后面；直接写 postgresql:// 会让
    # SQLAlchemy 去找 psycopg2。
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
        # 和以前一样的启动流程：先跑迁移，再配角色 + 授权。保留在
        # postgres.py 里，这套顺序只有一个实现。
        from .postgres import PostgresStorage

        PostgresStorage._bootstrap(DATABASE_ADMIN_URL)
        self.engine = _make_engine(DATABASE_URL)
        self._profiles = SmProfileRepository(self)
        self._events = SmEventRepository(self)
        self._nutrition = SmNutritionRepository(self)
        self._sleep = SmSleepRepository(self)
        self._conversations = SmConversationRepository(self)
        self._users = SmUserRepository(self)

    # ---- session 辅助 ----

    @contextmanager
    def tenant(self, user_id: str):
        """绑定到单个租户的 session。所有受 RLS 保护的表都必须用它。"""
        with Session(self.engine, expire_on_commit=False) as session:
            with session.begin():
                session.execute(
                    text("SELECT set_config('app.current_user_id', :uid, true)"),
                    {"uid": user_id},
                )
                yield session

    @contextmanager
    def plain(self):
        """不带租户 GUC 的 session——app_users 和 tenant_audit 没有 RLS。"""
        with Session(self.engine, expire_on_commit=False) as session:
            with session.begin():
                yield session

    # ---- 仓储实现 ----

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
                # 应用角色绝不能是超级用户，否则 RLS 会被绕过。
                "rls_enforced": not is_super,
                "pool_size": self.engine.pool.size(),
            }
        except Exception as exc:
            return {"backend": self.name, "status": "error", "error": str(exc)}


# ─────────────────────────── 档案 ───────────────────────────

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
            # 在 session 内取出数据：session 关闭后实例会 detached，
            # 再访问任何属性都会抛 DetachedInstanceError。
            data = dict(row.data) if row else None
        return self._with_defaults(data)

    def delete(self, user_id: str) -> None:
        with self.store.tenant(user_id) as s:
            s.execute(delete(UserProfile).where(UserProfile.user_id == user_id))

    # save() 继承自 ProfileRepository，那里把它别名到 merge()。
    # 把它实现成整体覆盖，会悄悄把局部更新变成
    # 整个档案替换。

    def merge(self, user_id: str, patch: dict) -> dict:
        """原子局部更新：一条语句里做 `data || patch`。

        在 Python 里 get() -> 修改 -> save() 会丢并发更新；每个写入者都会把自己
        那份过期快照写回去。
        """
        patch = {k: v for k, v in patch.items() if k != "user_id"}
        full = {**DEFAULT_PROFILE, **patch}     # 仅首次插入时使用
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

# ─────────────────────────── 事件 ───────────────────────────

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


# ─────────────────── 饮食 / 睡眠（每日日志） ───────────────────

def _as_date(value) -> date_cls:
    """归一化成 date 对象。

    调用方传的是 ISO 字符串。不做这一步，SQLAlchemy 会把参数绑成 VARCHAR，
    Postgres 会拒绝 `date = character varying`。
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


# ─────────────────────────── 对话 ───────────────────────────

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
        # 删除 id 小于等于“保留的第 keep 新行”的所有记录。没有
        # 这一行时子查询为 NULL，`id <= NULL` 不会删任何东西。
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


# ─────────────────────────── 用户 ───────────────────────────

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
            # auth.create_user 只捕获 ValueError；ORM 抛的是
            # IntegrityError，不处理会变成 500。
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
        # 只统计活跃租户：软删除账号不能通过
        # current_user_id 里的 token 校验。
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
