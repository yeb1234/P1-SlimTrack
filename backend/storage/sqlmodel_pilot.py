"""SQLModel pilot for one table (health_events).

Not wired into the app. This exists to answer a single question before
committing to a rewrite: **can an ORM session coexist with the RLS scheme this
project uses?**

The scheme requires every transaction to run
`set_config('app.current_user_id', <uid>, true)` before touching a tenant table.
`SET LOCAL` does not accept bind parameters, so the session must call set_config
as a function inside an explicit transaction. If that works, an ORM is viable; if
it silently leaks rows, the whole idea is dead regardless of how nice the models
look.

Run: python -m backend.storage.sqlmodel_pilot
"""

import os
import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

from sqlalchemy import Column, func, select, text
from sqlalchemy.dialects.postgresql import JSONB
# Session must come from sqlmodel: it adds .exec(), which the sqlalchemy one lacks
from sqlmodel import Field, Session, SQLModel, create_engine

DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://slimtrack_app:slimtrack_app_pw@127.0.0.1:5433/slimtrack"
)

# One engine for the process, same as the existing psycopg pool.
_engine = None


def engine():
    global _engine
    if _engine is None:
        _engine = create_engine(
            DATABASE_URL.replace("postgresql://", "postgresql+psycopg://"),
            pool_size=5,
            max_overflow=5,
            pool_pre_ping=True,
        )
    return _engine


class HealthEvent(SQLModel, table=True):
    """Mirror of the health_events table. No migrations are generated from this
    — Alembic already owns the schema; the model only describes it."""

    __tablename__ = "health_events"

    event_id: str = Field(primary_key=True)
    user_id: str
    event_type: str
    event_time: str
    source: Optional[str] = None
    payload: Dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSONB, nullable=False)
    )
    confidence: Optional[float] = None
    warnings: Optional[List[Any]] = Field(default=None, sa_column=Column(JSONB))
    created_at: str


@contextmanager
def tenant_session(user_id: str):
    """A session scoped to one tenant.

    set_config(..., true) is transaction-local, so the surrounding transaction
    must be explicit — otherwise the setting can outlive the request and leak
    into whatever runs next on that connection.
    """
    with Session(engine()) as session:
        with session.begin():
            session.exec(
                text("SELECT set_config('app.current_user_id', :uid, true)"),
                params={"uid": user_id},
            )
            yield session


def read_events(user_id: str) -> List[dict]:
    with tenant_session(user_id) as session:
        # scalars(), not exec(): with SQLAlchemy 2.0 semantics select(Model)
        # yields Row objects and model_dump() would not exist on them.
        rows = session.scalars(
            select(HealthEvent).where(HealthEvent.user_id == user_id)
        ).all()
    return [r.model_dump() for r in rows]


def count_events(user_id: str) -> int:
    with tenant_session(user_id) as session:
        return session.scalar(
            select(func.count())
            .select_from(HealthEvent)
            .where(HealthEvent.user_id == user_id)
        )


def insert_event(user_id: str, event: dict) -> dict:
    with tenant_session(user_id) as session:
        obj = HealthEvent(**{**event, "user_id": user_id})
        session.add(obj)
        session.flush()
        data = obj.model_dump()
    return data


def _main() -> None:
    """Pilot report: correctness, RLS, and cost versus raw SQL."""
    from backend.storage import get_storage

    tenant_a = "pilot_a"
    tenant_b = "pilot_b"

    print("== SQLModel 试点：health_events ==\n")

    # 1. 写入
    pilot_id = f"evt_pilot_{int(time.time() * 1000)}"
    stored = insert_event(tenant_a, {
        "event_id": pilot_id,
        "event_type": "weight_recorded",
        "event_time": "2026-11-16T08:00:00+08:00",
        "payload": {"value_kg": 70.5},
        "created_at": "2026-11-16T08:00:00+08:00",
    })
    print(f"写入: {stored['event_id']} payload={stored['payload']}")

    # 2. 读回（本租户）
    rows_a = read_events(tenant_a)
    print(f"A 读到 {len(rows_a)} 条")

    # 3. RLS：B 不应看到 A 的数据
    rows_b = read_events(tenant_b)
    print(f"B 读到 {len(rows_b)} 条  <- 关键：必须是 0")

    # 4. 绕过 session 直接查（模拟 RLS 关掉的情况，作为对照）
    from sqlalchemy import text as sql_text

    with Session(engine()) as s:
        total = s.scalar(sql_text("SELECT count(*) FROM health_events"))
    print(f"不带 set_config 时能看到 {total} 行  <- RLS 兜底体现在这里（应为 0 或很少）")

    # 5. 成本对比：ORM 读 vs 手写 SQL 读
    repo = get_storage().events

    t0 = time.perf_counter()
    for _ in range(50):
        read_events(tenant_a)
    orm_ms = (time.perf_counter() - t0) / 50 * 1000

    t0 = time.perf_counter()
    for _ in range(50):
        repo.read(tenant_a)
    raw_ms = (time.perf_counter() - t0) / 50 * 1000

    print(f"\n50 次读：ORM {orm_ms:.2f}ms/次  手写 {raw_ms:.2f}ms/次  "
          f"（差 {orm_ms - raw_ms:+.2f}ms）")

    # 清理
    with tenant_session(tenant_a) as session:
        session.exec(sql_text("DELETE FROM health_events WHERE event_id=:eid"),
                     params={"eid": pilot_id})
    print("\n试点数据已清理")


if __name__ == "__main__":
    _main()
