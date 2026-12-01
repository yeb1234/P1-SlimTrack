"""Prompt/copy versions are immutable, publishable and rollback-able.

Run without a live backend; this only needs PostgreSQL because version
allocation and the "one active row" invariant are database guarantees.
"""

import os
import sys
import tempfile
import uuid
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, ".")

from backend.domain.content import (  # noqa: E402
    CONTENT_ROOT,
    clear_cache,
    discover_files,
    get_active,
    list_versions,
    publish,
    rollback,
    show_version,
    sync_from_files,
)

ADMIN_DSN = os.getenv("DATABASE_ADMIN_URL", "")
APP_DSN = os.getenv("DATABASE_URL", "")


def check(name, condition, extra=""):
    print(("PASS " if condition else "FAIL ") + name + (f" {extra}" if not condition and extra else ""))
    if not condition:
        raise AssertionError(name)


def main():
    repo_content = Path(__file__).resolve().parents[3] / "content"
    discovered = {item.key for item in discover_files()}
    check("默认内容根目录指向仓库 content/", CONTENT_ROOT == repo_content)
    check("默认内容包含平台期模板", "mcp.plateau_breakthrough" in discovered)

    if not ADMIN_DSN or not APP_DSN:
        print("SKIP: DATABASE_ADMIN_URL / DATABASE_URL not set")
        return

    plateau = get_active("prompt", "mcp.plateau_breakthrough", dsn=APP_DSN, use_cache=False)
    check("平台期模板可运行时读取", "平台期" in (plateau or ""), plateau[:80] if plateau else "")

    key = "testcase." + uuid.uuid4().hex[:10]
    root = Path(tempfile.mkdtemp(prefix="slimtrack-content-"))
    prompt_dir = root / "prompts"
    prompt_dir.mkdir(parents=True)
    prompt_file = prompt_dir / f"{key}.md"
    prompt_file.write_text("第一版：说人话。\n", encoding="utf-8")

    created: list[int] = []
    try:
        rows = sync_from_files(admin_dsn=ADMIN_DSN, root=root, created_by="pytest")
        first = [r for r in rows if r["key"] == key]
        check("首次同步创建 v1", len(first) == 1 and first[0]["version"] == 1)
        check("首次同步自动 active", first[0]["status"] == "active")
        created.append(1)

        # Same bytes: idempotent, no v2.
        rows = sync_from_files(admin_dsn=ADMIN_DSN, root=root, created_by="pytest")
        same = [r for r in rows if r["key"] == key][0]
        check("内容未变不新增版本", same["action"] == "unchanged" and same["version"] == 1)

        prompt_file.write_text("第二版：先给结论。\n", encoding="utf-8")
        rows = sync_from_files(admin_dsn=ADMIN_DSN, root=root, created_by="pytest")
        second = [r for r in rows if r["key"] == key][0]
        check("内容变化生成 v2 draft", second["version"] == 2 and second["status"] == "draft")
        created.append(2)

        active = show_version("prompt", key, admin_dsn=ADMIN_DSN)
        check("发布前 active 仍是 v1", active and active["version"] == 1)

        published = publish("prompt", key, 2, admin_dsn=ADMIN_DSN)
        check("publish 切到 v2", published["version"] == 2)
        active = show_version("prompt", key, admin_dsn=ADMIN_DSN)
        check("active 只有一个 v2", active and active["version"] == 2)

        clear_cache()
        runtime = get_active("prompt", key, dsn=APP_DSN, use_cache=False)
        check("应用角色读到 active 内容", runtime == "第二版：先给结论。\n")

        rollback("prompt", key, 1, admin_dsn=ADMIN_DSN)
        active = show_version("prompt", key, admin_dsn=ADMIN_DSN)
        check("rollback 回到 v1", active and active["version"] == 1)

        versions = [v for v in list_versions(kind="prompt", key=key, admin_dsn=ADMIN_DSN)]
        check("版本历史保留 v1/v2", [v["version"] for v in versions] == [2, 1])

        with psycopg.connect(ADMIN_DSN, autocommit=True, row_factory=dict_row) as conn:
            active_count = conn.execute(
                "SELECT count(*) AS n FROM content_versions "
                "WHERE kind='prompt' AND content_key=%s AND status='active'",
                (key,),
            ).fetchone()["n"]
        check("同一 key 只有一个 active", active_count == 1)
    finally:
        try:
            with psycopg.connect(ADMIN_DSN, autocommit=True) as conn:
                conn.execute(
                    "DELETE FROM content_versions WHERE kind='prompt' AND content_key=%s",
                    (key,),
                )
        finally:
            clear_cache("prompt", key)
            for child in sorted(root.rglob("*"), reverse=True):
                child.unlink() if child.is_file() else child.rmdir()
            root.rmdir()


if __name__ == "__main__":
    main()
