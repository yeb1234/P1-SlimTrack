#!/usr/bin/env python
"""把标准 demo 人设 seed 进隔离测试栈。

读取 ``backend/tests/fixtures/demo_fixture.json``（从业务库只读导出的档案 +
事件），通过后端存储层写入。幂等：插入前先清掉被 seed 的用户 id 对应的行。

档案来源约定：隔离测试库和业务库共享同一套档案基线。权威来源在仓库里：

* ``default`` ——代码常量 ``backend.db.storage.defaults.DEFAULT_PROFILE``。
* ``demo_xiaoming / demo_xiaohong / demo_xiaowang`` ——``scripts/fixtures/demo_users.json``。

``var/profiles/*.json`` 是被 gitignore 的本地运行时产物；存在时只作为可选
覆盖。本地 JSON 缺失必须回退到仓库来源，绝不能跳行或报错。其余快照档案来自
fixture。

在测试应用容器内运行：

    docker compose --project-directory . -f deploy/compose/docker-compose.test.yml exec test-app python scripts/seed_test_demo.py
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FIXTURE = os.path.join(ROOT, "backend", "tests", "fixtures", "demo_fixture.json")
DEMO_USERS_JSON = os.path.join(ROOT, "scripts", "fixtures", "demo_users.json")
PROFILES_DIR = os.path.join(ROOT, "var", "profiles")
BUSINESS_TZ = timezone(timedelta(hours=8))

# demo 用户 id，其基线来自仓库跟踪的 demo_users.json seed。
DEMO_IDS = ("demo_xiaoming", "demo_xiaohong", "demo_xiaowang")


def _load_default_profile() -> dict:
    """default 行：DEFAULT_PROFILE 常量，可选本地 JSON 覆盖。"""
    override = os.path.join(PROFILES_DIR, "default.json")
    if os.path.exists(override):
        with open(override, encoding="utf-8") as f:
            return json.load(f)
    from backend.db.storage.defaults import DEFAULT_PROFILE
    return dict(DEFAULT_PROFILE)


def _load_demo_profiles() -> dict[str, dict]:
    """demo 行来自仓库跟踪的 demo_users.json；本地 JSON 是可选覆盖。"""
    with open(DEMO_USERS_JSON, encoding="utf-8") as f:
        users = json.load(f)["users"]
    profiles = {u["user_id"]: dict(u["profile"]) for u in users}
    for uid in list(profiles):
        override = os.path.join(PROFILES_DIR, f"{uid}.json")
        if os.path.exists(override):
            with open(override, encoding="utf-8") as f:
                profiles[uid] = json.load(f)
    return profiles


def _rebase_events(events: list[dict]) -> list[dict]:
    """按 seed 日平移快照日期，让数据留在窗口内。

    fixture 存的是只读快照（固定 2026-10-17 … 2026-11-15）。固定快照大约 30 天
    后就会掉出 30 天趋势窗口，所以这里保留原始日序，但按业务时区重映射到
    ``seed_day - span … seed_day - 1``。时刻、payload 值和事件顺序都不动。
    """
    now = datetime.now(BUSINESS_TZ)
    today = now.date()

    def _date(ev: dict) -> datetime.date:
        return datetime.fromisoformat(ev["event_time"]).date()

    dates = [_date(ev) for ev in events]
    dmin, dmax = min(dates), max(dates)
    span = (dmax - dmin).days

    for ev in events:
        dt = datetime.fromisoformat(ev["event_time"])
        ordinal = (dt.date() - dmin).days
        target = today - timedelta(days=span - ordinal)
        ev["event_time"] = dt.replace(
            year=target.year, month=target.month, day=target.day
        ).isoformat()
        payload = ev.get("payload") or {}
        if "date" in payload:
            payload["date"] = target.isoformat()
        ev["created_at"] = now.astimezone(timezone.utc).isoformat()
    return events


def main() -> int:
    import psycopg

    from backend.db.data_store import append_events_batch
    from backend.db.profiles import save_profile

    with open(FIXTURE, encoding="utf-8") as f:
        fixture = json.load(f)

    events = _rebase_events(fixture["events"])

    admin_dsn = os.environ["DATABASE_ADMIN_URL"]
    fixture_ids = [p["user_id"] for p in fixture["profiles"]]
    baseline_ids = ["default", *DEMO_IDS]
    # default / demos 不是 fixture 快照行；也要包含它们，
    # 避免重 seed 后留下过期行。
    cleanup_ids = fixture_ids + [u for u in baseline_ids if u not in fixture_ids]

    # 档案计划：先放 fixture 快照，再用仓库跟踪的基线行
    # 填 `default` 并覆盖三条 demo 记录。
    plan: dict[str, dict] = {p["user_id"]: p["data"] for p in fixture["profiles"]}
    plan["default"] = _load_default_profile()
    plan.update(_load_demo_profiles())

    # 清掉旧行，避免重 seed 撞主键冲突或产生重复。
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        conn.execute("DELETE FROM health_events WHERE user_id = ANY(%s)", (cleanup_ids,))
        conn.execute("DELETE FROM user_profiles WHERE user_id = ANY(%s)", (cleanup_ids,))

    for uid, data in plan.items():
        save_profile(uid, data)

    by_user: dict[str, list[dict]] = {}
    for event in events:
        by_user.setdefault(event["user_id"], []).append(event)
    for uid, user_events in by_user.items():
        append_events_batch(uid, user_events)

    print(f"[seed] {len(plan)} profiles, {len(events)} events written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
