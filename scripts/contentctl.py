#!/usr/bin/env python3
"""Operate the versioned prompt/copy store.

Examples (run from the repository root):

    python scripts/contentctl.py sync
    python scripts/contentctl.py sync --activate
    python scripts/contentctl.py list --kind prompt
    python scripts/contentctl.py show --kind prompt --key chat.system
    python scripts/contentctl.py publish --kind prompt --key chat.system --version 2
    python scripts/contentctl.py rollback --kind prompt --key chat.system --to 1
    python scripts/contentctl.py diff --kind prompt --key chat.system --from 1 --to 2

`sync` inserts changed files as drafts. The first version of a key is active
automatically. Use `publish` after reviewing a draft, or `sync --activate` when
you deliberately want the latest file live.
"""

from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

# Allow `python scripts/contentctl.py` from the repository root without an
# editable install.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.domain.content import (  # noqa: E402
    KINDS,
    list_versions,
    publish,
    rollback,
    show_version,
    sync_from_files,
)


def _print_rows(rows: list[dict]) -> None:
    if not rows:
        print("(no rows)")
        return
    print(f"{'KIND':<7} {'KEY':<30} {'VER':>4} {'STATUS':<9} {'CREATED_BY':<12} CHECKSUM")
    for row in rows:
        print(
            f"{row['kind']:<7} {row['content_key']:<30} {row['version']:>4} "
            f"{row['status']:<9} {str(row.get('created_by') or ''):<12} "
            f"{str(row.get('checksum') or '')[:12]}"
        )


def cmd_sync(args) -> int:
    results = sync_from_files(
        admin_dsn=args.dsn,
        activate_new=args.activate,
        created_by="contentctl",
        root=args.dir,
    )
    for row in results:
        print(
            f"{row['action']:<10} {row['kind']}/{row['key']} "
            f"v{row['version']} [{row['status']}]"
        )
    drafts = [row for row in results if row["status"] == "draft"]
    if drafts:
        print("\n有未发布的 draft。确认内容后执行 publish，或使用 sync --activate。")
    return 0


def cmd_list(args) -> int:
    rows = list_versions(
        kind=args.kind,
        key=args.key,
        limit=args.limit,
        admin_dsn=args.dsn,
    )
    _print_rows(rows)
    return 0


def cmd_show(args) -> int:
    row = show_version(args.kind, args.key, args.version, admin_dsn=args.dsn)
    if not row:
        print(f"not found: {args.kind}/{args.key}", file=sys.stderr)
        return 1
    print(f"# {row['kind']}/{row['content_key']} v{row['version']} [{row['status']}]")
    print(f"# checksum={row['checksum']} created_by={row['created_by']}")
    print()
    print(row["content"], end="" if row["content"].endswith("\n") else "\n")
    return 0


def cmd_publish(args) -> int:
    result = publish(args.kind, args.key, args.version, admin_dsn=args.dsn)
    print(f"published {result['kind']}/{result['key']} v{result['version']}")
    return 0


def cmd_rollback(args) -> int:
    result = rollback(args.kind, args.key, args.to, admin_dsn=args.dsn)
    print(f"rolled back {result['kind']}/{result['key']} to v{result['version']}")
    return 0


def cmd_diff(args) -> int:
    left = show_version(args.kind, args.key, args.from_version, admin_dsn=args.dsn)
    right = show_version(args.kind, args.key, args.to_version, admin_dsn=args.dsn)
    if not left or not right:
        print("version not found", file=sys.stderr)
        return 1
    diff = difflib.unified_diff(
        left["content"].splitlines(keepends=True),
        right["content"].splitlines(keepends=True),
        fromfile=f"{args.key} v{args.from_version}",
        tofile=f"{args.key} v{args.to_version}",
    )
    sys.stdout.writelines(diff)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="SlimTrack prompt/copy version manager")
    parser.add_argument("--dsn", default=None, help="admin PostgreSQL DSN (default: env)")
    sub = parser.add_subparsers(dest="command", required=True)

    sync = sub.add_parser("sync", help="import changed content files as versions")
    sync.add_argument("--activate", action="store_true", help="publish new versions immediately")
    sync.add_argument("--dir", default=None, help="content root (default: content/)")
    sync.set_defaults(func=cmd_sync)

    listing = sub.add_parser("list", help="list versions")
    listing.add_argument("--kind", choices=KINDS)
    listing.add_argument("--key")
    listing.add_argument("--limit", type=int, default=100)
    listing.set_defaults(func=cmd_list)

    show = sub.add_parser("show", help="print a version (default: active)")
    show.add_argument("--kind", choices=KINDS, required=True)
    show.add_argument("--key", required=True)
    show.add_argument("--version", type=int)
    show.set_defaults(func=cmd_show)

    pub = sub.add_parser("publish", help="activate a version")
    pub.add_argument("--kind", choices=KINDS, required=True)
    pub.add_argument("--key", required=True)
    pub.add_argument("--version", type=int, required=True)
    pub.set_defaults(func=cmd_publish)

    rb = sub.add_parser("rollback", help="activate an older version")
    rb.add_argument("--kind", choices=KINDS, required=True)
    rb.add_argument("--key", required=True)
    rb.add_argument("--to", type=int, required=True)
    rb.set_defaults(func=cmd_rollback)

    diff = sub.add_parser("diff", help="diff two versions")
    diff.add_argument("--kind", choices=KINDS, required=True)
    diff.add_argument("--key", required=True)
    diff.add_argument("--from", dest="from_version", type=int, required=True)
    diff.add_argument("--to", dest="to_version", type=int, required=True)
    diff.set_defaults(func=cmd_diff)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
