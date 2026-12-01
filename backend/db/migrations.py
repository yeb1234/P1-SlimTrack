"""启动时迁移执行器。

迁移在启动时跑，而不是作为部署步骤。本项目以一个 compose 栈交付；手动步骤
迟早会被跳过，然后代码就跑在它不认识的 schema 上。

这里必须处理两件事：

1. **并发。** WEB_CONCURRENCY=4 时每个 worker 会同时调用。Postgres DDL 会
   加锁，并发的相同 DDL 会死锁。session advisory lock 把它们串行化：第一个
   worker 迁移，其余短暂阻塞，然后发现没活可干。
2. **冷启动。** docker compose 可能在 Postgres 完成 initdb 之前就启动应用，
   所以连接失败时用旧 bootstrap 同一套退避重试。

URL 来自 DATABASE_ADMIN_URL：迁移需要 DDL 权限，而应用角色刻意没有
（RLS 正依赖这个分离）。
"""

import logging
import time
from pathlib import Path

import psycopg

logger = logging.getLogger("slimtrack.migrations")

HERE = Path(__file__).resolve().parent
_ALEMBIC_INI = HERE / "alembic.ini"
_MIGRATIONS_DIR = HERE / "alembic"

# 任意但固定：只要所有进程认同同一个常量即可。
_LOCK_ID = 0x511A7ACC


def upgrade_to_head(admin_dsn: str, attempts: int = 15) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(_ALEMBIC_INI))
    cfg.set_main_option("script_location", str(_MIGRATIONS_DIR))
    # ConfigParser 会对值做 % 插值；密码里带 % 时
    # 会在这里炸掉。
    cfg.set_main_option("sqlalchemy.url", _sqlalchemy_url(admin_dsn).replace("%", "%%"))

    last_error = None
    for attempt in range(attempts):
        try:
            with psycopg.connect(admin_dsn, autocommit=True) as lock_conn:
                lock_conn.execute("SELECT pg_advisory_lock(%s)", (_LOCK_ID,))
                try:
                    command.upgrade(cfg, "head")
                finally:
                    lock_conn.execute("SELECT pg_advisory_unlock(%s)", (_LOCK_ID,))
            # Alembic 的 env.py 里 fileConfig 会把 root logger 重置成 WARN，
            # 并换成自己的 stderr handler；迁移跑完后恢复应用配置的
            # handler/级别，否则这个进程的第一个请求就会丢掉审计行。
            from backend.core.logging import setup_logging
            setup_logging()
            logger.info("migrations: at head")
            return
        except psycopg.OperationalError as exc:
            last_error = exc
            time.sleep(min(0.5 * (attempt + 1), 3.0))

    raise RuntimeError(f"migrations failed after {attempts} attempts: {last_error}")


def _sqlalchemy_url(dsn: str) -> str:
    """psycopg3 藏在自定义驱动名后面。

    SQLAlchemy 会把 `postgresql://` 映射到 psycopg2，但项目没装（应用用的是
    psycopg 3）。`postgresql+psycopg://` 才会选 v3 方言。
    """
    if dsn.startswith("postgresql://"):
        return "postgresql+psycopg://" + dsn[len("postgresql://"):]
    return dsn


def current_revision(admin_dsn: str) -> str:
    """数据库里记录的 revision（从未迁移时为 ''）。"""
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        try:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        except psycopg.errors.UndefinedTable:
            return ""
    return row[0] if row else ""
