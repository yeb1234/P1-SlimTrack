"""Alembic environment.

The URL is read from DATABASE_ADMIN_URL at runtime: migrations need DDL rights,
which the application role deliberately does not have (RLS depends on that).
"""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config

if config.config_file_name is not None:
    # disable_existing_loggers=False: this env runs in-process inside the app
    # (lazy first DB access), not only under the alembic CLI. The stock default
    # disables every pre-existing logger, which silently drops the app's
    # request/MCP/LLM audit lines.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

url = os.getenv("DATABASE_ADMIN_URL") or config.get_main_option("sqlalchemy.url")
# SQLAlchemy maps postgresql:// to psycopg2; this project uses psycopg 3.
if url and url.startswith("postgresql://"):
    url = "postgresql+psycopg://" + url[len("postgresql://"):]
if url:
    config.set_main_option("sqlalchemy.url", url)

target_metadata = None   # no ORM models: this project writes SQL directly


def run_migrations_offline() -> None:
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
