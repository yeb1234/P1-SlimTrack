"""Load prompts/copy from versioned files or PostgreSQL.

The files under ``content/`` are the reviewable source of truth. PostgreSQL is
the runtime source of truth: ``content_versions`` keeps every published version
with a checksum, and exactly one row per ``kind/key`` can be active.

Runtime reads prefer the active PostgreSQL row; if the database is unavailable
(or has not been seeded yet) the loader falls back to the file with the same key
so a fresh clone still boots. Writes (sync/publish/rollback) are intentionally
kept out of the request path and live in ``scripts/contentctl.py``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import string
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json

from ..core.config import DATABASE_ADMIN_URL, DATABASE_URL

logger = logging.getLogger("slimtrack.content")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONTENT_ROOT = Path(os.getenv("CONTENT_DIR", str(PROJECT_ROOT / "content")))
CACHE_TTL_SECONDS = float(os.getenv("CONTENT_CACHE_TTL_SECONDS", "30"))
KINDS = ("prompt", "copy")
_SUFFIX = {"prompt": ".md", "copy": ".json"}

_CACHE: dict[tuple[str, str], tuple[float, str]] = {}


@dataclass(frozen=True)
class ContentFile:
    kind: str
    key: str
    path: Path
    content: str
    checksum: str


def _checksum(text: str) -> str:
    # Normalise line endings so a Windows checkout and a Linux container do
    # not create two versions of the same reviewed prompt.
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def _read_text(path: Path) -> str:
    # Normalise line endings at the boundary; prompts are text, not binary.
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")


def discover_files(root: Path | str | None = None) -> list[ContentFile]:
    """Return every prompt/copy file in a stable order.

    Naming convention: ``prompts/chat.system.md`` -> ``("prompt", "chat.system")``.
    Subdirectories are flattened with dots, which keeps DB keys readable while
    still allowing a future ``prompts/report/...`` layout.
    """
    base_root = Path(root) if root else CONTENT_ROOT
    found: list[ContentFile] = []
    for kind in KINDS:
        base = base_root / ("prompts" if kind == "prompt" else "copy")
        if not base.exists():
            continue
        for path in sorted(base.rglob(f"*{_SUFFIX[kind]}")):
            if not path.is_file() or path.name.startswith("."):
                continue
            relative = path.relative_to(base).with_suffix("").as_posix()
            key = relative.replace("/", ".")
            content = _read_text(path)
            found.append(
                ContentFile(
                    kind=kind,
                    key=key,
                    path=path,
                    content=content,
                    checksum=_checksum(content),
                )
            )
    return found


def _file_for_key(kind: str, key: str, root: Path | str | None = None) -> ContentFile | None:
    for item in discover_files(root):
        if item.kind == kind and item.key == key:
            return item
    return None


def _connect(dsn: str):
    return psycopg.connect(dsn, connect_timeout=3, row_factory=dict_row)


def _cache_get(kind: str, key: str) -> str | None:
    entry = _CACHE.get((kind, key))
    if not entry:
        return None
    saved_at, value = entry
    if time.monotonic() - saved_at > CACHE_TTL_SECONDS:
        _CACHE.pop((kind, key), None)
        return None
    return value


def _cache_put(kind: str, key: str, value: str) -> str:
    _CACHE[(kind, key)] = (time.monotonic(), value)
    return value


def clear_cache(kind: str | None = None, key: str | None = None) -> None:
    if kind is None and key is None:
        _CACHE.clear()
        return
    for cache_key in list(_CACHE):
        if (kind is None or cache_key[0] == kind) and (key is None or cache_key[1] == key):
            _CACHE.pop(cache_key, None)


def get_active(
    kind: str,
    key: str,
    default: str | None = None,
    *,
    dsn: str | None = None,
    use_cache: bool = True,
) -> str | None:
    """Return the active content, falling back to the matching file.

    A missing active row is not treated as a hard failure: during a cold start
    the migration/seed may not have run yet, and tests often run without a
    database. The file is the deterministic fallback.
    """
    cached = _cache_get(kind, key) if use_cache else None
    if cached is not None:
        return cached

    try:
        with _connect(dsn or DATABASE_URL) as conn:
            row = conn.execute(
                """SELECT content
                   FROM content_versions
                   WHERE kind=%s AND content_key=%s AND status='active'
                   ORDER BY version DESC
                   LIMIT 1""",
                (kind, key),
            ).fetchone()
        if row and row.get("content") is not None:
            return _cache_put(kind, key, row["content"])
    except Exception as exc:
        logger.warning("content db read failed kind=%s key=%s: %s", kind, key, exc)

    fallback = _file_for_key(kind, key)
    if fallback is not None:
        return _cache_put(kind, key, fallback.content)
    if default is not None:
        return _cache_put(kind, key, default)
    return None


def get_prompt(key: str, default: str | None = None, *, dsn: str | None = None) -> str | None:
    return get_active("prompt", key, default, dsn=dsn)


def get_copy(key: str, default: str | None = None, *, dsn: str | None = None) -> str | None:
    return get_active("copy", key, default, dsn=dsn)


def get_copy_json(key: str, default: object | None = None, *, dsn: str | None = None) -> object:
    raw = get_copy(key, None, dsn=dsn)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning("copy %s is not valid JSON: %s", key, exc)
        return default


def render_prompt(key: str, default: str | None = None, **values: object) -> str:
    template = get_prompt(key, default) or ""
    # Templates use ${name}; safe_substitute keeps a missing optional value from
    # breaking a health response, which is worse than an unfilled placeholder.
    return string.Template(template).safe_substitute(values)


def _active_row(conn, kind: str, key: str):
    return conn.execute(
        """SELECT id, version, checksum, status
           FROM content_versions
           WHERE kind=%s AND content_key=%s AND status='active'
           LIMIT 1""",
        (kind, key),
    ).fetchone()


def sync_from_files(
    *,
    admin_dsn: str | None = None,
    activate_new: bool = False,
    created_by: str = "contentctl",
    root: Path | str | None = None,
) -> list[dict]:
    """Insert changed files as a new immutable version.

    The first version for a key is active automatically. Later file changes are
    drafts unless ``activate_new`` is true, so editing a file cannot silently
    change production prompts before review.
    """
    items = discover_files(root)
    if not items:
        return []

    results: list[dict] = []
    with _connect(admin_dsn or DATABASE_ADMIN_URL) as conn:
        for item in items:
            try:
                source = str(item.path.relative_to(PROJECT_ROOT))
            except ValueError:
                source = str(item.path)
            # Serialise version allocation for this key. A unique constraint
            # still protects us if a future caller bypasses this lock.
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s)::bigint)",
                (f"{item.kind}:{item.key}",),
            )
            latest = conn.execute(
                """SELECT id, version, checksum, status
                   FROM content_versions
                   WHERE kind=%s AND content_key=%s
                   ORDER BY version DESC
                   LIMIT 1""",
                (item.kind, item.key),
            ).fetchone()
            active = _active_row(conn, item.kind, item.key)

            if latest and latest["checksum"] == item.checksum:
                # File is unchanged. If it is the only version and nothing is
                # active yet, activate it so a cold bootstrap converges.
                if not active and (activate_new or latest["version"] == 1):
                    conn.execute(
                        """UPDATE content_versions
                           SET status='active', activated_at=now()
                           WHERE id=%s""",
                        (latest["id"],),
                    )
                    results.append(
                        {
                            "kind": item.kind,
                            "key": item.key,
                            "version": latest["version"],
                            "status": "active",
                            "action": "activated",
                            "path": str(item.path),
                        }
                    )
                else:
                    results.append(
                        {
                            "kind": item.kind,
                            "key": item.key,
                            "version": latest["version"],
                            "status": latest["status"],
                            "action": "unchanged",
                            "path": str(item.path),
                        }
                    )
                continue

            version = (latest["version"] + 1) if latest else 1
            status = "active" if (activate_new or not active) else "draft"
            if status == "active":
                conn.execute(
                    """UPDATE content_versions
                       SET status='archived'
                       WHERE kind=%s AND content_key=%s AND status='active'""",
                    (item.kind, item.key),
                )
            conn.execute(
                """INSERT INTO content_versions
                   (kind, content_key, version, content, checksum, status,
                    metadata, created_by, activated_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,
                           CASE WHEN %s='active' THEN now() ELSE NULL END)""",
                (
                    item.kind,
                    item.key,
                    version,
                    item.content,
                    item.checksum,
                    status,
                    Json({"source": source}),
                    created_by,
                    status,
                ),
            )
            results.append(
                {
                    "kind": item.kind,
                    "key": item.key,
                    "version": version,
                    "status": status,
                    "action": "created",
                    "path": str(item.path),
                }
            )

    clear_cache()
    return results


def publish(
    kind: str,
    key: str,
    version: int,
    *,
    admin_dsn: str | None = None,
) -> dict:
    with _connect(admin_dsn or DATABASE_ADMIN_URL) as conn:
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s)::bigint)", (f"{kind}:{key}",)
        )
        row = conn.execute(
            """SELECT id, version, checksum, status
               FROM content_versions
               WHERE kind=%s AND content_key=%s AND version=%s""",
            (kind, key, version),
        ).fetchone()
        if not row:
            raise ValueError(f"content not found: {kind}/{key} v{version}")
        conn.execute(
            """UPDATE content_versions
               SET status='archived'
               WHERE kind=%s AND content_key=%s AND status='active'""",
            (kind, key),
        )
        conn.execute(
            """UPDATE content_versions
               SET status='active', activated_at=now()
               WHERE id=%s""",
            (row["id"],),
        )
    clear_cache(kind, key)
    return {"kind": kind, "key": key, "version": version, "status": "active"}


def rollback(kind: str, key: str, version: int, *, admin_dsn: str | None = None) -> dict:
    """Publishing an older immutable version is the rollback path."""
    return publish(kind, key, version, admin_dsn=admin_dsn)


def list_versions(
    *,
    kind: str | None = None,
    key: str | None = None,
    limit: int = 100,
    admin_dsn: str | None = None,
) -> list[dict]:
    clauses = []
    params: list[object] = []
    if kind:
        clauses.append("kind=%s")
        params.append(kind)
    if key:
        clauses.append("content_key=%s")
        params.append(key)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(int(limit), 500)))
    with _connect(admin_dsn or DATABASE_ADMIN_URL) as conn:
        rows = conn.execute(
            f"""SELECT kind, content_key, version, status, checksum,
                       created_by, created_at, activated_at
                FROM content_versions
                {where}
                ORDER BY kind, content_key, version DESC
                LIMIT %s""",
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def show_version(
    kind: str,
    key: str,
    version: int | None = None,
    *,
    admin_dsn: str | None = None,
) -> dict | None:
    with _connect(admin_dsn or DATABASE_ADMIN_URL) as conn:
        if version is None:
            row = conn.execute(
                """SELECT kind, content_key, version, status, content, checksum,
                          created_by, created_at, activated_at
                   FROM content_versions
                   WHERE kind=%s AND content_key=%s AND status='active'
                   LIMIT 1""",
                (kind, key),
            ).fetchone()
        else:
            row = conn.execute(
                """SELECT kind, content_key, version, status, content, checksum,
                          created_by, created_at, activated_at
                   FROM content_versions
                   WHERE kind=%s AND content_key=%s AND version=%s""",
                (kind, key, version),
            ).fetchone()
    return dict(row) if row else None


def bootstrap(*, admin_dsn: str | None = None) -> list[dict]:
    """Seed an empty content table from files; never overwrite an active version."""
    try:
        with _connect(admin_dsn or DATABASE_ADMIN_URL) as conn:
            row = conn.execute("SELECT count(*) AS n FROM content_versions").fetchone()
        if int(row["n"]) > 0:
            return []
        return sync_from_files(admin_dsn=admin_dsn, created_by="bootstrap")
    except Exception as exc:
        logger.warning("content bootstrap skipped: %s", exc)
        return []
