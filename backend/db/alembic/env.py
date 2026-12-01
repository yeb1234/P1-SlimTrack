"""Alembic 环境。

URL 在运行时从 DATABASE_ADMIN_URL 读取：迁移需要 DDL 权限，
而应用角色刻意没有这个权限（RLS 正依赖这一点）。
"""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config

if config.config_file_name is not None:
    # disable_existing_loggers=False：这个环境也会在应用进程内运行
    # （首次懒加载访问数据库时），不只跑在 alembic CLI 下。默认值会
    # 禁用所有已存在的 logger，把应用的请求/MCP/LLM 审计日志静默丢掉。
    fileConfig(config.config_file_name, disable_existing_loggers=False)

url = os.getenv("DATABASE_ADMIN_URL") or config.get_main_option("sqlalchemy.url")
# SQLAlchemy 会把 postgresql:// 映射到 psycopg2；这个项目用的是 psycopg 3。
if url and url.startswith("postgresql://"):
    url = "postgresql+psycopg://" + url[len("postgresql://"):]
if url:
    config.set_main_option("sqlalchemy.url", url)

target_metadata = None   # 没有 ORM 模型：这个项目直接写 SQL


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
