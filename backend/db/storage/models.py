"""镜像迁移后 schema 的 SQLModel 定义。

Alembic 拥有 schema（backend/migrations/versions）。这些模型只负责描述它，
所以任何地方都没有 autogenerate，也没有 create_all——数据库由迁移构建，
不一致会表现为测试失败，而不是悄悄 ALTER。

列类型严格跟随迁移。`health_events.event_time` 和 `.created_at` 是 TEXT，
不是 timestamp——要改只能走未来的迁移，不是模型定义能决定的。
"""

from datetime import date, datetime
from typing import Optional

from sqlalchemy import BigInteger, Column, DateTime, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class UserProfile(SQLModel, table=True):
    __tablename__ = "user_profiles"

    user_id: str = Field(primary_key=True)
    data: dict = Field(sa_column=Column(JSONB, nullable=False))
    created_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), server_default=func.now())
    )
    updated_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), server_default=func.now())
    )


class HealthEvent(SQLModel, table=True):
    __tablename__ = "health_events"

    event_id: str = Field(primary_key=True)
    user_id: str = Field(sa_column=Column(Text, nullable=False, index=True))
    event_type: str
    event_time: str
    source: Optional[str] = None
    payload: dict = Field(
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    )
    confidence: Optional[float] = None
    warnings: Optional[list] = Field(default=None, sa_column=Column(JSONB))
    created_at: str


class NutritionLog(SQLModel, table=True):
    __tablename__ = "nutrition_logs"

    id: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, primary_key=True, autoincrement=True)
    )
    user_id: str
    log_date: date
    meal_type: str
    foods: list = Field(
        sa_column=Column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    )
    water_ml: int = Field(default=0, sa_column=Column(Integer, nullable=False, server_default=text("0")))
    notes: str = Field(default="", sa_column=Column(Text, server_default=text("''::text")))
    created_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), server_default=func.now())
    )


class SleepLog(SQLModel, table=True):
    __tablename__ = "sleep_logs"

    id: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, primary_key=True, autoincrement=True)
    )
    user_id: str
    log_date: date
    sleep_hours: float
    quality: str = Field(default="", sa_column=Column(Text, server_default=text("''::text")))
    bed_time: str = Field(default="", sa_column=Column(Text, server_default=text("''::text")))
    wake_time: str = Field(default="", sa_column=Column(Text, server_default=text("''::text")))
    notes: str = Field(default="", sa_column=Column(Text, server_default=text("''::text")))
    created_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), server_default=func.now())
    )


class ConversationMessage(SQLModel, table=True):
    __tablename__ = "conversation_messages"

    id: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, primary_key=True, autoincrement=True)
    )
    user_id: str
    role: str
    content: str
    created_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), server_default=func.now())
    )


class AppUser(SQLModel, table=True):
    """这张表没有 RLS 策略：它是身份存储，租户隔离在仓储层强制执行
    （见 get_credential）。"""

    __tablename__ = "app_users"

    user_id: str = Field(primary_key=True)
    username: str = Field(sa_column=Column(Text, nullable=False, unique=True))
    salt: str
    password_hash: str
    created_at: int = Field(sa_column=Column(BigInteger, nullable=False))
    status: str = Field(default="active", sa_column=Column(Text, nullable=False, server_default=text("'active'::text")))
    deleted_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    last_seen_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True))
    )
    event_quota: Optional[int] = None
    llm_daily_quota: Optional[int] = None


class TenantAudit(SQLModel, table=True):
    __tablename__ = "tenant_audit"

    id: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, primary_key=True, autoincrement=True)
    )
    user_id: str
    action: str
    detail: dict = Field(
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    )
    at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(timezone=True), server_default=func.now())
    )
