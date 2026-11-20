"""Concurrency probes: do concurrent writes lose data?

Not a pass/fail gate — it *measures* behaviour so we know what to fix.
"""
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

BASE = sys.argv[1] if len(sys.argv) > 1 else os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")


def call(method, path, data=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=25) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except Exception:
            return exc.code, {}
    except Exception as exc:
        return -1, {"error": repr(exc)}


def _register(prefix: str) -> str:
    status, auth = call("POST", "/api/v2/auth/register",
                        {"username": prefix + uuid.uuid4().hex[:8], "password": "secret123"})
    token = auth.get("access_token")
    if not token:
        raise RuntimeError(
            f"注册失败（多半是限流，先清 slimtrack:rl:* 再跑）：status={status} body={auth}"
        )
    return token


def probe_events(n=12):
    token = _register("conc")

    def one(i):
        return call("POST", "/api/v2/events",
                    {"event_type": "probe_concurrent", "payload": {"i": i}}, token)

    with ThreadPoolExecutor(max_workers=n) as pool:
        statuses = list(pool.map(one, range(n)))
    ok = sum(1 for s, _ in statuses if s == 200)
    _, listing = call("GET", "/api/v2/events", token=token)
    stored = sum(1 for e in listing.get("events", []) if e.get("event_type") == "probe_concurrent")
    print(f"[events]  concurrent={n} http_ok={ok} stored={stored}  "
          f"{'OK' if stored == n else 'LOST %d' % (n - stored)}")
    return stored, n


def probe_nutrition(n=12):
    uid = "conc_nut_" + uuid.uuid4().hex[:6]

    def one(i):
        return call("POST", "/nutrition-log", {
            "user_id": uid, "date": "2026-11-15", "meal_type": "snack",
            "foods": [{"name": f"item{i}", "kcal": 10}], "water_ml": 0,
        })

    with ThreadPoolExecutor(max_workers=n) as pool:
        statuses = list(pool.map(one, range(n)))
    ok = sum(1 for s, _ in statuses if s == 200)
    _, summary = call("GET", f"/nutrition-summary?user_id={uid}&date=2026-11-15")
    stored = len(summary.get("entries", []))
    print(f"[nutrition] concurrent={n} http_ok={ok} stored={stored}  "
          f"{'OK' if stored == n else 'LOST %d' % (n - stored)}")
    return stored, n


def probe_profile(n=8):
    token = _register("concp")
    fields = ["name", "gender", "height", "weight", "goal_weight", "age",
              "activity_level", "weekly_loss_target"]
    values = {"name": "并发名", "gender": "女", "height": 170, "weight": 60.0,
              "goal_weight": 55.0, "age": 30, "activity_level": "轻度", "weekly_loss_target": 0.3}

    def one(field):
        return call("PUT", "/api/v2/profile", {"data": {field: values[field]}}, token)

    with ThreadPoolExecutor(max_workers=n) as pool:
        list(pool.map(one, fields[:n]))
    _, prof = call("GET", "/api/v2/profile", token=token)
    p = prof.get("profile", {})
    kept = sum(1 for f in fields[:n] if p.get(f) == values[f])
    print(f"[profile]   concurrent={n} fields_kept={kept}/{n}  "
          f"{'OK' if kept == n else 'LOST %d' % (n - kept)}")
    return kept, n


if __name__ == "__main__":
    print(f"target={BASE}\n")
    a = probe_events()
    b = probe_nutrition()
    c = probe_profile()
    print("\nsummary: events=%s/%s nutrition=%s/%s profile=%s/%s" % (a + b + c))
