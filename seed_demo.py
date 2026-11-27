# -*- coding: utf-8 -*-
"""Seed demo data for SlimTrack - two sample users with realistic health records."""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend.user_profiles import save_profile
from backend.data_store import append_event, write_events, EVENTS_DIR, event_path


# --- Demo user definitions (loaded from JSON to avoid Windows encoding issues) ---

DEMO_USERS_JSON = os.path.join(
    os.path.dirname(__file__), "scripts", "fixtures", "demo_users.json"
)


def days_ago(n: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=n)).isoformat()


def seed_user(user_id: str, profile: dict, weight_trend: list, diet_logs: list, water_logs: list):
    """Create profile and events for one demo user."""
    save_profile(user_id, profile)
    print("  [OK] Profile saved: %s (%s)" % (profile["name"], user_id))

    ep = event_path(user_id)
    if os.path.exists(ep):
        os.remove(ep)

    events = []
    n = len(weight_trend)
    for i, w in enumerate(weight_trend):
        day_offset = n - 1 - i
        events.append({
            "event_id": "%s_w_%03d" % (user_id, i + 1),
            "user_id": user_id,
            "event_type": "weight_recorded",
            "event_time": days_ago(day_offset),
            "source": "demo_seed",
            "payload": {"value_kg": w},
            "confidence": 1.0,
            "warnings": [],
            "created_at": days_ago(day_offset),
        })

    for i, meal in enumerate(diet_logs):
        events.append({
            "event_id": "%s_d_%03d" % (user_id, i + 1),
            "user_id": user_id,
            "event_type": "diet_logged",
            "event_time": days_ago(n - 1 - i),
            "source": "demo_seed",
            "payload": meal,
            "confidence": 1.0,
            "warnings": [],
            "created_at": days_ago(n - 1 - i),
        })

    for i, water in enumerate(water_logs):
        events.append({
            "event_id": "%s_h_%03d" % (user_id, i + 1),
            "user_id": user_id,
            "event_type": "water_logged",
            "event_time": days_ago(n - 1 - i),
            "source": "demo_seed",
            "payload": water,
            "confidence": 1.0,
            "warnings": [],
            "created_at": days_ago(n - 1 - i),
        })

    write_events(user_id, events)
    print("  [OK] Events: %d total (%d weight + %d diet + %d water)" % (
        len(events), len(weight_trend), len(diet_logs), len(water_logs)))


if __name__ == "__main__":
    with open(DEMO_USERS_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    print("[*] Seeding SlimTrack demo data...\n")
    for user in data["users"]:
        seed_user(
            user["user_id"],
            user["profile"],
            user["weight_trend"],
            user["diet_logs"],
            user["water_logs"],
        )
        print()

    print("[OK] Done! %d demo users created." % len(data["users"]))
    print("[API] http://127.0.0.1:12401/api/v1/users/demo_xiaoming/snapshot")
    print("[API] http://127.0.0.1:12401/api/v1/users/demo_xiaohong/snapshot")
    print("[API] http://127.0.0.1:12401/api/v1/users/demo_xiaowang/snapshot")
