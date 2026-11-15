"""SQLModel definitions mirroring the migrated schema.

Alembic owns the schema (backend/migrations/versions). These models only
describe it, so there is no autogenerate and no create_all anywhere — the
database is built by migrations, and a mismatch shows up as a failing test
rather than a silent ALTER.

Column types follow the migration exactly. `health_events.event_time` and
`.created_at` are TEXT, not timestamps — changing that is a future migration,
not something a model definition gets to decide.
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
    """No RLS policy on this table: it is the identity store, and tenant
    isolation for it is enforced in the repository layer (see get_credential)."""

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
