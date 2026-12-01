"""End-to-end probe for the device ingestion API.

Creates a throwaway tenant, uploads scale / sleep / vitals readings, checks
idempotency, tenant spoofing, validation and auth, then deletes and purges the
tenant. It never touches an existing demo account.

Run against the local container:

    python backend/eval/probes/probe_device_api.py http://127.0.0.1:12401
"""

import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:12401"
BUSINESS_TZ = timezone(timedelta(hours=8))


def call(method, path, data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode())
        except Exception:
            return exc.code, {}


def main():
    stamp = str(int(time.time()))
    username = "devprobe" + stamp
    today = datetime.now(BUSINESS_TZ).date()
    today_text = today.isoformat()
    yesterday_text = (today - timedelta(days=1)).isoformat()
    status, body = call("POST", "/api/v2/auth/register", {
        "username": username,
        "password": "Probe123456",
    })
    assert status == 200, (status, body)
    token = body["access_token"]

    try:
        status, snapshot = call("GET", "/api/v2/snapshot", token=token)
        assert status == 200 and not snapshot["data"]["weightLog"]
        assert not snapshot["data"]["sleepLog"]

        scale = {
            "device_id": "scale-probe",
            "external_id": "scale-" + stamp,
            "measured_at": "2026-11-16T07:30:00+08:00",
            "weight_kg": 78.6,
            "body_fat_percent": 22.4,
            "muscle_mass_kg": 58.2,
            "body_water_percent": 55.1,
            "bone_mass_kg": 3.1,
            "visceral_fat_level": 9,
            "bmr_kcal": 1680,
            "bmi": 25.4,
            # A body user_id must never win over the JWT tenant.
            "user_id": "spoofed",
        }
        status, body = call("POST", "/api/v2/devices/scale", scale, token)
        assert status == 200, (status, body)
        assert body["reading"]["weight_kg"] == 78.6
        assert body["reading"]["body_fat_percent"] == 22.4
        assert body["user_id"] != "spoofed"

        status, duplicate = call("POST", "/api/v2/devices/scale", scale, token)
        assert status == 200 and duplicate["deduplicated"] is True, (status, duplicate)
        status, events = call("GET", "/api/v2/events", token=token)
        assert status == 200 and len(events["events"]) == 1, events

        status, snapshot = call("GET", "/api/v2/snapshot", token=token)
        assert status == 200 and snapshot["data"]["weightLog"][-1]["w"] == 78.6
        status, latest = call("GET", "/api/v2/devices/scale/latest", token=token)
        assert status == 200 and latest["reading"]["body_fat_percent"] == 22.4
        status, history = call("GET", "/api/v2/devices/scale/history?limit=5", token=token)
        assert status == 200 and history["count"] == 1

        sleep = {
            "device_id": "band-probe",
            "external_id": "sleep-" + stamp,
            "measured_at": "2026-11-16T07:10:00+08:00",
            "sleep_date": "2026-11-16",
            "bed_time": "2026-11-15T23:20:00+08:00",
            "wake_time": "2026-11-16T07:10:00+08:00",
            "quality": "好",
            "deep_sleep_minutes": 92,
            "rem_sleep_minutes": 104,
            "light_sleep_minutes": 246,
            "awake_minutes": 18,
            "resting_heart_rate_bpm": 58,
            "hrv_ms": 46.2,
            "spo2_percent": 97.5,
        }
        status, body = call("POST", "/api/v2/devices/band/sleep", sleep, token)
        assert status == 200, (status, body)
        assert body["sleep"]["date"] == "2026-11-16"
        assert body["sleep"]["quality"] == "good"
        assert 7.7 <= body["sleep"]["sleep_hours"] <= 7.9, body["sleep"]

        status, duplicate = call("POST", "/api/v2/devices/band/sleep", sleep, token)
        assert status == 200 and duplicate["deduplicated"] is True
        status, snapshot = call("GET", "/api/v2/snapshot", token=token)
        assert status == 200
        assert snapshot["data"]["sleepLog"]["2026-11-16"]["hours"] == body["sleep"]["sleep_hours"]
        status, latest = call("GET", "/api/v2/devices/band/sleep/latest", token=token)
        assert status == 200 and latest["sleep"]["quality"] == "good"

        vitals = {
            "device_id": "band-probe",
            "external_id": "vitals-" + stamp,
            "measured_at": "2026-11-16T09:00:00+08:00",
            "heart_rate_bpm": 72,
            "resting_heart_rate_bpm": 58,
            "hrv_ms": 46.2,
            "spo2_percent": 97.5,
            "steps": 4200,
            "active_calories_kcal": 180,
            "stress_level": 34,
            "body_temperature_c": 36.5,
        }
        status, body = call("POST", "/api/v2/devices/band/vitals", vitals, token)
        assert status == 200 and body["vitals"]["steps"] == 4200
        status, latest = call("GET", "/api/v2/devices/band/vitals/latest", token=token)
        assert status == 200 and latest["vitals"]["heart_rate_bpm"] == 72

        bad_scale = dict(scale, weight_kg=10, external_id="bad-scale-" + stamp)
        status, body = call("POST", "/api/v2/devices/scale", bad_scale, token)
        assert status == 422, (status, body)
        bad_sleep = dict(sleep, quality="excellent", external_id="bad-sleep-" + stamp)
        status, body = call("POST", "/api/v2/devices/band/sleep", bad_sleep, token)
        assert status == 422, (status, body)
        status, body = call("GET", "/api/v2/devices/scale/latest")
        assert status == 401, (status, body)

        print(json.dumps({
            "scale": "ok", "sleep": "ok", "vitals": "ok",
            "idempotency": "ok", "spoof_user_id": "ignored",
            "validation": "ok", "auth": "ok",
        }, ensure_ascii=False))
    finally:
        # The probe tenant is disposable. Delete then purge; keep cleanup errors
        # non-fatal so a failed assertion still reports its real cause above.
        call("DELETE", "/api/v2/me", token=token)
        call("POST", "/api/v2/me/purge", token=token)


if __name__ == "__main__":
    main()
