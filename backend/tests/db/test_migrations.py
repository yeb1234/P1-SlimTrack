"""Migration state checks.

Alembic is only useful if the database is actually at head — otherwise the
migration files describe a schema nobody is running. These checks compare the
recorded revision against the script directory, and verify the tables the app
depends on actually exist.
"""
import os
import sys

sys.path.insert(0, ".")

import psycopg  # noqa: E402

FAILED = []
# 由 run_tests.py / 测试栈环境变量注入；未设置时跳过，绝不回落到业务库。
DSN = os.getenv("DATABASE_ADMIN_URL", "")

EXPECTED_TABLES = {
    "user_profiles", "health_events", "app_users", "nutrition_logs",
    "sleep_logs", "conversation_messages", "tenant_audit", "alembic_version",
}
EXPECTED_POLICIES = 5


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def test_at_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(os.path.join("backend", "db", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join("backend", "db", "alembic"))
    head = ScriptDirectory.from_config(cfg).get_current_head()

    with psycopg.connect(DSN, autocommit=True) as conn:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()

    current = row[0] if row else ""
    check("数据库迁移到 head", current == head, f"db={current} head={head}")


def test_tables_present():
    with psycopg.connect(DSN, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public'"
        ).fetchall()
    present = {r[0] for r in rows}
    missing = EXPECTED_TABLES - present
    check("业务表齐全", not missing, f"缺少 {missing}")
    check("alembic_version 存在", "alembic_version" in present)


def test_rls_enabled():
    with psycopg.connect(DSN, autocommit=True) as conn:
        rows = conn.execute("SELECT count(*) FROM pg_policies").fetchone()
        enabled = conn.execute(
            """SELECT count(*) FROM pg_class c
               JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE n.nspname='public' AND c.relrowsecurity"""
        ).fetchone()
    check(f"RLS 策略数量为 {EXPECTED_POLICIES}", rows[0] == EXPECTED_POLICIES, rows[0])
    check("RLS 已在表上启用", enabled[0] >= 5, enabled[0])


def test_idempotent_rerun():
    """Re-running upgrade at head must be a no-op, not an error."""
    from backend.db.migrations import upgrade_to_head

    try:
        upgrade_to_head(DSN, attempts=1)
        ok = True
        err = ""
    except Exception as exc:
        ok = False
        err = str(exc)[:120]
    check("重复执行迁移安全（幂等）", ok, err)


def test_second_migration_applied():
    """0002 adds an index; if it were skipped, the column would be unindexed."""
    with psycopg.connect(DSN, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename='tenant_audit'"
        ).fetchall()
    names = {r[0] for r in rows}
    check("0002 的索引已建", "idx_audit_action" in names, names)


if __name__ == "__main__":
    if not DSN:
        print("SKIP: DATABASE_ADMIN_URL not set")
        sys.exit(0)
    test_at_head()
    test_tables_present()
    test_rls_enabled()
    test_idempotent_rerun()
    test_second_migration_applied()
    print("\n%s" % ("ALL MIGRATION CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
