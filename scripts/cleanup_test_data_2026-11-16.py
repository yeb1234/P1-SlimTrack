"""Clean up test/scratch data from the SlimTrack business database.

上云验收（2026-11-16）数据治理线。测试账号与测试记录混进了业务库，本脚本
按白名单保留演示档案，删除其余租户及其全部业务行。

保留白名单：
    档案 user_id — default、demo_xiaoming、demo_xiaohong、demo_xiaowang
    账号 username — demo_a、demo_b（面试演示脚本里的双租户账号，运行时解析成
    实际的 u_ 开头 user_id 并入白名单）

安全约定
--------
* 默认 dry-run：只统计基线 / 保留 / 将删除行数，不写库。必须显式 ``--apply``
  才会真正删除。
* 幂等可重跑：``--apply`` 全部成功后再跑一遍，所有「将删除」计数为 0。
* 删除在单个事务里完成，任一语句失败整体回滚，不留半清状态。
* 必须以管理员（超级用户）连接：业务表开了 FORCE RLS，应用角色只能看到自己
  的租户；超级用户绕过 RLS 才能跨租户清理。DSN 走 ``DATABASE_ADMIN_URL``。
* 只允许连到库名 ``slimtrack``，防止误删其它库。

用法
----
    # 预演（默认，不写库）
    docker exec slimtrack-mcp python /tmp/cleanup_test_data_2026-11-16.py --dry-run

    # 实跑
    docker exec slimtrack-mcp python /tmp/cleanup_test_data_2026-11-16.py --apply
"""
import argparse
import os
import sys

import psycopg

#: 演示档案保留清单（按 user_id）。default 与三个 demo_* 是预置档案，
#: 它们的 user_id 固定。
DEMO_PROFILE_IDS = ("default", "demo_xiaoming", "demo_xiaohong", "demo_xiaowang")

#: 演示账号保留清单（按 username）。注册账号的 user_id 是 u_ 开头的随机串，
#: 每次部署都不同，只能按用户名解析后并入白名单；写死 u_xxx 在换库后必然失效。
DEMO_USERNAMES = ("demo_a", "demo_b")

#: 删除顺序：先明细/日志/审计，再档案，最后账号。表之间无外键，这里只是
#: 保持阅读上的依赖方向清晰。
TABLES = (
    "conversation_messages",
    "tenant_audit",
    "health_events",
    "nutrition_logs",
    "sleep_logs",
    "user_profiles",
    "app_users",
)

ADMIN_URL = os.getenv(
    "DATABASE_ADMIN_URL",
    "postgresql://slimtrack:slimtrack@localhost:12501/slimtrack",
)
EXPECTED_DB = "slimtrack"


def _effective_whitelist(conn) -> list[str]:
    """Static demo profile ids plus the user_ids behind the demo usernames."""
    ids = list(DEMO_PROFILE_IDS)
    if DEMO_USERNAMES:
        rows = conn.execute(
            "SELECT user_id FROM app_users WHERE username = ANY(%s)",
            (list(DEMO_USERNAMES),),
        ).fetchall()
        ids.extend(r[0] for r in rows)
    return ids


def _counts(conn, whitelist: list[str]) -> list[dict]:
    """Per-table baseline / retained / to-delete counts."""
    rows = []
    for table in TABLES:
        total, retained, to_delete = conn.execute(
            f"""
            SELECT count(*),
                   count(*) FILTER (WHERE user_id = ANY(%s)),
                   count(*) FILTER (WHERE user_id <> ALL(%s))
            FROM {table}
            """,
            (whitelist, whitelist),
        ).fetchone()
        rows.append({"table": table, "total": total,
                     "retained": retained, "to_delete": to_delete})
    return rows


def _orphans(conn, whitelist: list[str]) -> dict:
    """Profile-account orphan diagnostics.

    plain: 档案 user_id 在 app_users 里找不到（不含白名单口径）。
    non_whitelist: 上述孤儿中不属于保留白名单的行，清理后必须为 0。
    """
    plain = conn.execute(
        """
        SELECT count(*) FROM user_profiles p
        WHERE NOT EXISTS (SELECT 1 FROM app_users u WHERE u.user_id = p.user_id)
        """
    ).fetchone()[0]
    non_wl = conn.execute(
        """
        SELECT count(*) FROM user_profiles p
        WHERE NOT EXISTS (SELECT 1 FROM app_users u WHERE u.user_id = p.user_id)
          AND p.user_id <> ALL(%s)
        """,
        (whitelist,),
    ).fetchone()[0]
    return {"orphans_plain": plain, "orphans_non_whitelist": non_wl}


def _print_counts(label: str, counts: list[dict], orphans: dict,
                  whitelist: list[str]) -> None:
    print(f"== {label} ==")
    print(f"{'table':24} {'total':>8} {'retained':>9} {'to_delete':>10}")
    for r in counts:
        print(f"{r['table']:24} {r['total']:>8} {r['retained']:>9} {r['to_delete']:>10}")
    print(f"orphans_plain={orphans['orphans_plain']}  "
          f"orphans_non_whitelist={orphans['orphans_non_whitelist']}")
    print(f"whitelist={whitelist}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true",
                        help="只统计不写入（默认行为）")
    parser.add_argument("--apply", action="store_true",
                        help="真正执行删除；必须显式指定")
    args = parser.parse_args()

    if args.apply and args.dry_run:
        print("错误：--apply 与 --dry-run 不能同时指定", file=sys.stderr)
        return 2

    with psycopg.connect(ADMIN_URL, autocommit=False) as conn:
        dbname = conn.execute("SELECT current_database()").fetchone()[0]
        if dbname != EXPECTED_DB:
            print(f"错误：目标库是 {dbname!r}，本脚本只允许清理库名 {EXPECTED_DB!r}",
                  file=sys.stderr)
            return 2

        whitelist = _effective_whitelist(conn)
        counts = _counts(conn, whitelist)
        orphans = _orphans(conn, whitelist)
        _print_counts("预演统计（dry-run）" if not args.apply else "删除前统计",
                      counts, orphans, whitelist)

        if not args.apply:
            print("\n（dry-run，未写入任何数据）")
            return 0

        # 单事务删除：明细/日志/审计 → 档案 → 账号。
        deleted: dict[str, int] = {}
        try:
            for table in TABLES:
                cur = conn.execute(
                    f"DELETE FROM {table} WHERE user_id <> ALL(%s)",
                    (whitelist,),
                )
                deleted[table] = cur.rowcount
            conn.commit()
        except Exception:
            conn.rollback()
            raise

        print("\n== 实跑删除行数 ==")
        for table in TABLES:
            print(f"{table:24} {deleted[table]:>10}")

        # 删除后自检：非白名单残留必须为 0，档案只剩白名单行。
        after = _counts(conn, whitelist)
        after_orphans = _orphans(conn, whitelist)
        _print_counts("删除后自检", after, after_orphans, whitelist)

        residual = {r["table"]: r["to_delete"] for r in after if r["to_delete"]}
        if residual:
            print(f"错误：仍有非白名单残留：{residual}", file=sys.stderr)
            return 1
        if after_orphans["orphans_non_whitelist"] != 0:
            print("错误：存在非白名单孤儿档案", file=sys.stderr)
            return 1
        print("\n自检通过：业务库仅剩白名单演示档案及其数据。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
