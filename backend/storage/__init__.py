"""Storage factory — selects backend from configuration.

Set STORAGE_BACKEND=file (default) for local demo, =postgres for production.
"""

from ..config import STORAGE_BACKEND

_backend = None


def get_storage():
    global _backend
    if _backend is None:
        if STORAGE_BACKEND == "postgres":
            from .postgres import PostgresStorage
            _backend = PostgresStorage()
        else:
            from .file_store import FileStorage
            _backend = FileStorage()
    return _backend


def reset_storage() -> None:
    """For tests: force re-selection of the backend."""
    global _backend
    _backend = None
