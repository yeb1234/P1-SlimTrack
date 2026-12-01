"""Baseline: the schema as it existed before Alembic was introduced.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-16

This DDL is copied verbatim from the SCHEMA string that used to live in
storage/postgres.py, and it is frozen here on purpose: a baseline migration must
describe the past, not follow the code. Every table/index/ALTER uses
IF NOT EXISTS so the same migration can also be applied to a database that
already has the schema (which is the case for any install predating Alembic) —
alembic_version then records that it has been applied.

Statements run through exec_driver_sql rather than one op.execute per table:
the DO $$ block for RLS policies contains semicolons and would not survive naive
splitting.
"""
from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


SCHEMA_BASELINE = """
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


def upgrade() -> None:
    # The whole baseline is idempotent, so a database created before Alembic
    # existed converges to the same state as a fresh one.
    op.get_bind().exec_driver_sql(SCHEMA_BASELINE)


def downgrade() -> None:
    # Dropping is deliberately not automated: this is the initial schema and a
    # downgrade would destroy tenant data. Use a fresh database instead.
    raise NotImplementedError("baseline 不支持回滚，请重建数据库")
