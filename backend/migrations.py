"""Startup migration runner.

Migrations run at boot rather than as a deploy step. This ships as one compose
stack; a manual step is a step that eventually gets skipped, and then the code is
running against a schema it does not expect.

Two things this has to get right:

1. **Concurrency.** With WEB_CONCURRENCY=4 every worker calls this at the same
   moment. Postgres DDL takes locks, and concurrent identical DDL deadlocks. A
   session advisory lock serialises them: the first worker migrates, the rest
   block briefly, then find nothing to do.
2. **Cold starts.** docker compose can start the app before Postgres finishes
   initdb, so connection failures retry with the same backoff the old bootstrap
   used.

The URL comes from DATABASE_ADMIN_URL: migrations need DDL rights, and the
application role deliberately has none (RLS depends on that separation).
"""

import logging
import time
from pathlib import Path

import psycopg

logger = logging.getLogger("slimtrack.migrations")

HERE = Path(__file__).resolve().parent
_ALEMBIC_INI = HERE / "alembic.ini"
_MIGRATIONS_DIR = HERE / "migrations"

# Arbitrary but fixed: any constant works as long as every process agrees.
_LOCK_ID = 0x511A7ACC


def upgrade_to_head(admin_dsn: str, attempts: int = 15) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(_ALEMBIC_INI))
    cfg.set_main_option("script_location", str(_MIGRATIONS_DIR))
    # ConfigParser performs %-interpolation on values; a password containing %
    # would otherwise blow up here.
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
            # Alembic's env.py fileConfig resets the root logger to WARN and
            # swaps in its own stderr handler; restore the app's configured
            # handlers/level once the migration pass is over, otherwise the
            # first request of this process drops its audit lines.
            from backend.logging_setup import setup_logging
            setup_logging()
            logger.info("migrations: at head")
            return
        except psycopg.OperationalError as exc:
            last_error = exc
            time.sleep(min(0.5 * (attempt + 1), 3.0))

    raise RuntimeError(f"migrations failed after {attempts} attempts: {last_error}")


def _sqlalchemy_url(dsn: str) -> str:
    """psycopg3 lives behind the custom driver name.

    SQLAlchemy maps `postgresql://` to psycopg2, which is not installed (the app
    uses psycopg 3). `postgresql+psycopg://` selects the v3 dialect.
    """
    if dsn.startswith("postgresql://"):
        return "postgresql+psycopg://" + dsn[len("postgresql://"):]
    return dsn


def current_revision(admin_dsn: str) -> str:
    """Revision recorded in the database ('' when never migrated)."""
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        try:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        except psycopg.errors.UndefinedTable:
            return ""
    return row[0] if row else ""
