"""Probe every non-LLM endpoint and report status + suspicious results.

Usage: python backend/eval/probes/probe_endpoints.py [base_url]
LLM endpoints are probed separately (they are slow / rate-limited).
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

BASE = sys.argv[1] if len(sys.argv) > 1 else os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
UID = "probe_" + uuid.uuid4().hex[:6]
TODAY = "2026-11-15"
RESULTS = []


def req(method, path, data=None, token=None, expect=200, label=""):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:
            status, payload = resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            payload = json.load(exc)
        except Exception:
            payload = {"raw": exc.read()[:200].decode("utf-8", "replace")}
    except Exception as exc:
        status, payload = -1, {"error": repr(exc)}

    ok = status == expect
    RESULTS.append((ok, method, path, status, expect, label))
    print(("OK  " if ok else "FAIL") + f" {method:6} {path:52} {status} (want {expect}) {label}")
    if not ok:
        print("      ->", str(payload)[:300])
    return status, payload


def main():
    print(f"target={BASE}  probe_user={UID}\n")

    # --- liveness / readiness ---
    req("GET", "/health")
    req("GET", "/ready")

    # --- nutrition ---
    req("POST", "/nutrition-log", {"user_id": UID, "date": TODAY, "meal_type": "breakfast",
                                   "foods": [{"name": "鸡蛋", "kcal": 78, "protein": 6, "carbs": 1, "fat": 5}],
                                   "water_ml": 300})
    req("POST", "/nutrition-log", {"user_id": UID, "date": TODAY, "meal_type": "lunch", "foods": [], "water_ml": 0},
        expect=400, label="empty foods should 400")
    req("POST", "/nutrition-log", {"user_id": UID, "date": "not-a-date", "meal_type": "lunch",
                                   "foods": [{"name": "X", "kcal": 10}]},
        expect=400, label="bad date rejected")
    _, nut = req("GET", f"/nutrition-summary?user_id={UID}&date={TODAY}")
    if nut.get("daily_summary"):
        s = nut["daily_summary"]
        print(f"      nutrition summary: kcal={s['kcal']} protein={s['protein']} water={s['water_ml']}")

    # --- sleep ---
    req("POST", "/sleep-log", {"user_id": UID, "date": TODAY, "sleep_hours": 7.5, "quality": "good",
                               "bed_time": "23:30", "wake_time": "07:00"})
    req("POST", "/sleep-log", {"user_id": UID, "date": TODAY, "sleep_hours": 25}, expect=400,
        label="25h should 400")
    req("POST", "/sleep-log", {"user_id": UID, "date": TODAY, "sleep_hours": 0}, expect=400,
        label="0h should 400")
    req("GET", f"/sleep-summary?user_id={UID}&date={TODAY}")

    # --- weight recommendation ---
    req("POST", "/recommend-weight", {"height": 176, "weight": 78.6, "age": 34, "gender": "male",
                                      "activity_level": "moderate"})
    req("POST", "/recommend-weight", {"height": 50, "weight": 78.6, "age": 34}, expect=400,
        label="height 50 should 400")

    # --- v1 profile sections ---
    req("GET", f"/profile/{UID}")
    req("POST", "/profile", {"user_id": UID, "data": {"name": "探针"}})
    req("POST", "/sync-metrics", {"user_id": UID, "data": {"weight": 70.1}})
    req("GET", f"/api/v1/users/{UID}/snapshot")
    req("GET", f"/api/v1/users/{UID}/profile")
    req("PUT", "/api/v1/users/profile", {"user_id": UID, "data": {"name": "探针2", "age": 30}})
    req("GET", f"/api/v1/users/{UID}/body-state")
    req("PUT", "/api/v1/users/body-state", {"user_id": UID, "data": {"current_weight_kg": 69.9}})
    req("GET", f"/api/v1/users/{UID}/habits")
    req("PUT", "/api/v1/users/habits", {"user_id": UID, "data": {"water_goal_ml": 2200}})

    # --- dietary preferences ---
    req("GET", f"/api/v1/users/{UID}/dietary-preferences")
    req("PUT", "/api/v1/users/dietary-preferences",
        {"user_id": UID, "food_dislikes": [{"food": "香菜", "substitute": "葱", "reason": "味道"}]})
    req("POST", f"/api/v1/users/food-dislike?user_id={UID}", {"food": "折耳根", "reason": "不喜欢"})
    req("DELETE", f"/api/v1/users/food-dislike/{urllib.parse.quote('香菜')}?user_id={UID}")
    _, diet = req("GET", f"/api/v1/users/{UID}/dietary-preferences")
    print("      food_dislikes now:", [d.get("food") for d in diet.get("food_dislikes", [])])

    # --- events ---
    req("POST", "/api/v1/users/events", {"user_id": UID, "event_type": "weight_recorded",
                                         "payload": {"value_kg": 69.5}})
    req("POST", "/api/v1/users/events/batch", {"user_id": UID, "events": [
        {"event_type": "water_logged", "payload": {"ml": 250}},
        {"event_type": "meal_logged", "payload": {"kcal": 500}},
    ]})
    req("GET", f"/api/v1/users/{UID}/events?limit=10")
    req("GET", f"/api/v1/users/{UID}/events?event_type=weight_recorded")

    # --- v2 auth + tenant isolation ---
    _, ta = req("POST", "/api/v2/auth/register",
                {"username": "probeA" + UID[-6:], "password": "secret123"})
    _, tb = req("POST", "/api/v2/auth/register",
                {"username": "probeB" + UID[-6:], "password": "secret123"})
    tok_a, tok_b = ta.get("access_token"), tb.get("access_token")
    req("GET", "/api/v2/me", token=tok_a)
    req("GET", "/api/v2/me", expect=401, label="no token should 401")
    req("PUT", "/api/v2/profile", {"data": {"weight": 65.3, "name": "A租户"}}, token=tok_a)
    req("GET", "/api/v2/profile", token=tok_b)
    req("GET", "/api/v2/snapshot", token=tok_a)
    req("POST", "/api/v2/events", {"event_type": "weight_recorded", "payload": {"value_kg": 65.0}}, token=tok_a)
    req("GET", "/api/v2/events", token=tok_a)
    req("GET", "/api/v2/cache/stats", token=tok_a)
    req("POST", "/api/v2/cache/warmup", token=tok_a)
    req("POST", "/api/v2/auth/logout", token=tok_a)
    req("GET", "/api/v2/me", token=tok_a, expect=401, label="revoked should 401")

    # --- static (HTML, not JSON) ---
    for p, want in [("/", 200), ("/interview", 200), ("/favicon.ico", 204)]:
        try:
            with urllib.request.urlopen(BASE + p, timeout=10) as resp:
                size = len(resp.read())
                RESULTS.append((resp.status == want, "GET", p, resp.status, want, f"{size}B"))
                print(f"OK   GET    {p:52} {resp.status} ({size} bytes)")
        except Exception as exc:
            RESULTS.append((False, "GET", p, -1, 200, repr(exc)))
            print(f"FAIL GET    {p:52} {exc!r}")

    passed = sum(1 for r in RESULTS if r[0])
    failed = [r for r in RESULTS if not r[0]]
    print(f"\n{passed}/{len(RESULTS)} as expected")
    if failed:
        print("\nMISMATCHES:")
        for _, m, p, got, want, label in failed:
            print(f"  {m} {p} -> {got} (want {want}) {label}")


if __name__ == "__main__":
    main()
