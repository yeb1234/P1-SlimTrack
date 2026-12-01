"""Move conversation history out of the profile JSONB into conversation_messages.

Why: history used to live in `profile["conversation_history"]` and every chat
turn rewrote the whole array (read-modify-write). It now lives in an append-only
table; this script backfills anything still sitting in the old field.

Idempotent — the legacy field is cleared only after a successful copy, and
`append_many` runs in a single transaction, so a re-run finds nothing to do.

    python scripts/migrate_conversations.py --dry-run
    python scripts/migrate_conversations.py
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import psycopg
from psycopg.rows import dict_row

from backend.core import cache
from backend.db.storage import get_storage

ADMIN_URL = os.getenv(
    "DATABASE_ADMIN_URL",
    "postgresql://slimtrack:slimtrack@localhost:12501/slimtrack",
)

QUERY = """
SELECT user_id, data->'conversation_history' AS hist
FROM user_profiles
WHERE jsonb_typeof(data->'conversation_history') = 'array'
  AND jsonb_array_length(data->'conversation_history') > 0
ORDER BY user_id
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="只统计，不写入")
    parser.add_argument("--keep", type=int, default=60, help="每个用户保留最近 N 条")
    args = parser.parse_args()

    with psycopg.connect(ADMIN_URL, row_factory=dict_row) as conn:
        rows = conn.execute(QUERY).fetchall()

    total = sum(len(r["hist"] or []) for r in rows)
    print(f"发现 {len(rows)} 个用户、{total} 条旧历史")
    if args.dry_run:
        print("（dry-run，未写入）")
        return 0
    if not rows:
        print("无需迁移")
        return 0

    storage = get_storage()
    done_users = done_msgs = failed = 0
    for row in rows:
        uid, hist = row["user_id"], row["hist"] or []
        try:
            storage.conversations.append_many(uid, hist, keep=args.keep)
            storage.profiles.merge(uid, {"conversation_history": []})
            cache.delete(cache.profile_key(uid))
            done_users += 1
            done_msgs += len(hist)
        except Exception as exc:
            failed += 1
            print(f"  跳过 {uid}: {type(exc).__name__}: {exc}")

    print(f"已迁移 {done_users} 个用户 / {done_msgs} 条消息"
          + (f"，失败 {failed} 个" if failed else ""))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
