#!/usr/bin/env python
"""Seed the canonical demo personas into the isolated test stack.

Reads ``backend/tests/fixtures/demo_fixture.json`` (profiles + events exported
read-only from the business DB) and writes them through the backend storage
layer. Idempotent: rows for the seeded user ids are cleared before insert.

Profile source convention: the isolated test DB and the business DB share the
same profile baseline. Authoritative sources are tracked in the repo:

* ``default`` — code constant ``backend.db.storage.defaults.DEFAULT_PROFILE``.
* ``demo_xiaoming / demo_xiaohong / demo_xiaowang`` — ``scripts/fixtures/demo_users.json``.

``var/profiles/*.json`` is a gitignored local runtime artifact; if present
it acts only as an optional override. A missing local JSON must fall back to
the repo source and never skip a row or raise. The remaining snapshot profiles
come from the fixture.

Run inside the test-app container:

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

# Demo user ids whose baseline comes from the tracked demo_users.json seed.
DEMO_IDS = ("demo_xiaoming", "demo_xiaohong", "demo_xiaowang")


def _load_default_profile() -> dict:
    """default row: DEFAULT_PROFILE constant, optional local JSON override."""
    override = os.path.join(PROFILES_DIR, "default.json")
    if os.path.exists(override):
        with open(override, encoding="utf-8") as f:
            return json.load(f)
    from backend.db.storage.defaults import DEFAULT_PROFILE
    return dict(DEFAULT_PROFILE)


def _load_demo_profiles() -> dict[str, dict]:
    """Demo rows from tracked demo_users.json; local JSON is an optional override."""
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
    """Shift snapshot dates relative to the seed day so they stay in window.

    The fixture stores a read-only snapshot (fixed 2026-10-17 … 2026-11-15).
    A fixed snapshot would fall out of the 30-day trend window after ~30 days,
    so here the original day-order is preserved but remapped to
    ``seed_day - span … seed_day - 1`` in the business timezone. Time of day,
    payload values and event order are untouched.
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
    # default / demos are not fixture snapshot rows; include them so a
    # re-seed does not leave a stale row behind.
    cleanup_ids = fixture_ids + [u for u in baseline_ids if u not in fixture_ids]

    # Profile plan: fixture snapshot first, then repo-tracked baseline rows
    # fill `default` and override the three demo entries.
    plan: dict[str, dict] = {p["user_id"]: p["data"] for p in fixture["profiles"]}
    plan["default"] = _load_default_profile()
    plan.update(_load_demo_profiles())

    # Clear previous rows so re-seeding does not hit PK conflicts or duplicates.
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
