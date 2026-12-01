"""Storage factory.

Postgres is the only backend. The file/SQLite implementation was removed: it
existed to bootstrap the demo before Postgres was in place, and every method had
to be written twice (three times counting the abstraction). Keeping it meant
paying that cost forever for a code path nothing ran.

A stale STORAGE_BACKEND=file now fails loudly instead of silently falling back —
a deployment that thinks it is writing files while actually writing Postgres is
a worse outcome than a startup error.
"""

from backend.core.config import STORAGE_BACKEND

_backend = None


def get_storage():
    global _backend
    if _backend is None:
        if STORAGE_BACKEND != "postgres":
            raise RuntimeError(
                f"STORAGE_BACKEND={STORAGE_BACKEND!r} 不再支持：file 后端已移除。"
                "请设置 STORAGE_BACKEND=postgres（或删除该环境变量）。"
            )
        from .sqlmodel_store import SqlModelStorage
        _backend = SqlModelStorage()
    return _backend


def reset_storage() -> None:
    """For tests: force re-selection of the backend."""
    global _backend
    _backend = None
