"""Data-integrity regressions: the bugs found in the audit.

Each test maps to a real defect that shipped in 1.2.1 and was fixed on
fix/audit-and-repair:
- malformed dates were stored silently
- nutrition/sleep logs lived in unlocked JSON files (concurrent writes lost)
- profile updates rewrote the whole record (concurrent partial updates lost)
"""
import os
import subprocess
import sys
import uuid

sys.path.insert(0, ".")

from fastapi.testclient import TestClient

from backend.main import app

c = TestClient(app)
UID = "itg_" + uuid.uuid4().hex[:8]
TODAY = "2026-11-15"
FAILED = []


def check(name, cond, extra=""):
    if cond:
        print("PASS", name)
    else:
        FAILED.append(name)
        print("FAIL", name, extra)


def test_invalid_date_rejected():
    r = c.post("/nutrition-log", json={"user_id": UID, "date": "not-a-date",
                                       "meal_type": "lunch", "foods": [{"name": "x"}]})
    check("nutrition rejects bad date (400)", r.status_code == 400, r.status_code)

    r = c.post("/sleep-log", json={"user_id": UID, "date": "2026-13-40", "sleep_hours": 7})
    check("sleep rejects bad date (400)", r.status_code == 400, r.status_code)

    r = c.get(f"/nutrition-summary?user_id={UID}&date=oops")
    check("summary rejects bad date (400)", r.status_code == 400, r.status_code)


def test_nutrition_roundtrip():
    r = c.post("/nutrition-log", json={
        "user_id": UID, "date": TODAY, "meal_type": "breakfast",
        "foods": [{"name": "鸡蛋", "kcal": 78, "protein": 6, "carbs": 1, "fat": 5}],
        "water_ml": 250,
    })
    check("nutrition append 200", r.status_code == 200, r.status_code)
    s = r.json()["daily_summary"]
    check("nutrition summary kcal", s["kcal"] == 78, s)
    check("nutrition summary water", s["water_ml"] == 250, s)

    r = c.get(f"/nutrition-summary?user_id={UID}&date={TODAY}")
    body = r.json()
    check("nutrition list has 1 entry", len(body["entries"]) == 1, body)
    check("nutrition entry keeps date", body["entries"][0]["date"] == TODAY, body["entries"][0])

    r = c.post("/nutrition-log", json={"user_id": UID, "date": TODAY, "meal_type": "lunch",
                                       "foods": [], "water_ml": 0})
    check("empty foods rejected (400)", r.status_code == 400, r.status_code)


def test_sleep_roundtrip():
    r = c.post("/sleep-log", json={"user_id": UID, "date": TODAY, "sleep_hours": 7.5,
                                   "quality": "good", "bed_time": "23:30", "wake_time": "07:00"})
    check("sleep append 200", r.status_code == 200, r.status_code)
    check("sleep summary hours", r.json()["sleep_summary"]["sleep_hours"] == 7.5, r.json())

    r = c.post("/sleep-log", json={"user_id": UID, "date": TODAY, "sleep_hours": 25})
    check("sleep >24h rejected (400)", r.status_code == 400, r.status_code)

    r = c.get(f"/sleep-summary?user_id={UID}&date={TODAY}")
    check("sleep list has 1 entry", len(r.json()["entries"]) == 1, r.json())


def test_profile_partial_updates_accumulate():
    """Sequential partial updates must all survive (no full overwrite)."""
    patch = {"name": "完整性", "gender": "女", "height": 168,
             "weight": 58.5, "goal_weight": 54.0, "age": 29,
             "activity_level": "轻度", "weekly_loss_target": 0.4}
    for field, value in patch.items():
        r = c.put("/api/v1/users/body-state", json={"user_id": UID, "data": {field: value}})
        if field in ("name", "gender", "height", "age"):
            r = c.put("/api/v1/users/profile", json={"user_id": UID, "data": {field: value}})
        assert r.status_code == 200, (field, r.status_code)

    body = c.get(f"/api/v1/users/{UID}/snapshot").json()["snapshot"]
    got = {
        "name": body["profile"]["name"],
        "gender": body["profile"]["gender"],
        "height": body["profile"]["height_cm"],
        "weight": body["body_state"]["current_weight_kg"],
        "goal_weight": body["body_state"]["goal_weight_kg"],
        "age": body["profile"]["age"],
        "activity_level": body["body_state"]["activity_level"],
        "weekly_loss_target": body["body_state"]["weekly_loss_target_kg"],
    }
    check("all 8 partial fields kept", got == patch, got)


def test_legacy_string_dislikes_tolerated():
    """A hand-edited profile with plain strings must not 500 the API."""
    from backend.db.profiles import save_profile, get_profile
    save_profile(UID, {"food_dislikes": ["香菜", "折耳根"]})
    r = c.post(f"/api/v1/users/food-dislike?user_id={UID}", json={"food": "芹菜"})
    check("string dislikes tolerated on add", r.status_code == 200, r.text[:200])
    names = [d["food"] for d in get_profile(UID)["food_dislikes"]]
    check("legacy entries preserved", "香菜" in names and "芹菜" in names, names)

    r = c.delete(f"/api/v1/users/food-dislike/香菜?user_id={UID}")
    check("string dislikes tolerated on delete", r.status_code == 200, r.status_code)


def test_events_batch():
    """Batch insert must persist everything and apply the profile patch once."""
    uid = "bat_" + uuid.uuid4().hex[:6]
    events = [
        {"event_type": "water_logged", "payload": {"amount_ml": 100}},
        {"event_type": "water_logged", "payload": {"amount_ml": 200}},
        {"event_type": "weight_recorded", "payload": {"value_kg": 72.0}},
    ]
    r = c.post("/api/v1/users/events/batch", json={"user_id": uid, "events": events})
    check("batch reports count", r.status_code == 200 and r.json().get("count") == 3, r.text[:200])

    listed = c.get(f"/api/v1/users/{uid}/events?limit=10").json()["events"]
    check("batch persisted every event", len(listed) == 3, len(listed))

    snap = c.get(f"/api/v1/users/{uid}/snapshot").json()["snapshot"]
    check("batch applied weight", snap["body_state"]["current_weight_kg"] == 72.0, snap["body_state"])
    # height 176 -> 72 / 1.76^2 = 23.2
    check("batch recomputed BMI", snap["body_state"]["bmi"] == 23.2, snap["body_state"]["bmi"])

    empty = c.post("/api/v1/users/events/batch", json={"user_id": uid, "events": []})
    check("empty batch is a no-op", empty.status_code == 200 and empty.json().get("count") == 0,
          empty.text[:120])


def test_missing_llm_key_degrades_instead_of_crashing():
    """A deployment that forgot LLM_API_KEY must still boot and answer.

    Before the fix, SlimTrackAgent() raised OpenAIError at construction time,
    so every chat endpoint returned 500 instead of a configuration error.
    Run in a subprocess because the key is read at import time.
    """
    code = (
        "import os; os.environ['LLM_API_KEY'] = ''\n"
        "from backend.agent.chat import SlimTrackAgent, LLM_NOT_CONFIGURED\n"
        "a = SlimTrackAgent('probe_no_key')\n"
        "print('available=', a.available)\n"
        "out = a.chat('你好')\n"
        "print('is_config_error=', out['reply'] == LLM_NOT_CONFIGURED)\n"
        "print('is_503_signal=', out['reply'].startswith('抱歉，AI 服务暂时不可用'))\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "LLM_API_KEY"}
    env["LLM_API_KEY"] = ""
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True,
                          text=True, env=env, timeout=120)
    check("agent constructs without a key", proc.returncode == 0,
          (proc.stderr or proc.stdout)[-300:])
    check("reports itself unavailable", "available= False" in proc.stdout, proc.stdout[:200])
    check("returns a config error", "is_config_error= True" in proc.stdout, proc.stdout[:200])
    check("error is a 503 signal for callers", "is_503_signal= True" in proc.stdout,
          proc.stdout[:200])


def test_public_report_error_does_not_leak():
    """LLM failure must not echo provider internals to the client."""
    from backend.agent import chat as agent_mod
    original = agent_mod.SlimTrackAgent.chat
    try:
        agent_mod.SlimTrackAgent.chat = lambda self, msg, context=None, detailed=False, trace_route="chat": {
            "reply": "抱歉，AI 服务暂时不可用，请稍后重试。"
        }
        r = c.post("/exercise-advice", json={"user_id": UID})
        check("exercise-advice returns 503 on LLM failure", r.status_code == 503, r.status_code)
        check("no provider detail leaked", "sk-" not in r.text and "http" not in r.text.lower(), r.text[:200])
    finally:
        agent_mod.SlimTrackAgent.chat = original


def test_chat_request_boundaries():
    """v1 and v2 must reject the same empty/oversized chat payloads."""
    too_long = "x" * 2001

    r = c.post("/chat", json={"user_id": UID, "message": ""})
    check("v1 chat rejects empty message (422)", r.status_code == 422, r.status_code)
    r = c.post("/chat", json={"user_id": UID, "message": too_long})
    check("v1 chat rejects >2000 chars (422)", r.status_code == 422, r.status_code)
    r = c.post("/chat", json={"user_id": UID, "message": "hi",
                              "user_context": "y" * 20001})
    check("v1 chat rejects oversized context (422)", r.status_code == 422, r.status_code)

    username = "bound" + uuid.uuid4().hex[:8]
    reg = c.post("/api/v2/auth/register", json={"username": username, "password": "secret123"})
    check("boundary user registered", reg.status_code == 200, reg.text[:120])
    token = reg.json().get("access_token", "")
    headers = {"Authorization": "Bearer " + token}
    r = c.post("/api/v2/chat", json={"message": ""}, headers=headers)
    check("v2 chat rejects empty message (422)", r.status_code == 422, r.status_code)
    r = c.post("/api/v2/chat", json={"message": too_long}, headers=headers)
    check("v2 chat rejects >2000 chars (422)", r.status_code == 422, r.status_code)


if __name__ == "__main__":
    test_invalid_date_rejected()
    test_nutrition_roundtrip()
    test_sleep_roundtrip()
    test_profile_partial_updates_accumulate()
    test_legacy_string_dislikes_tolerated()
    test_events_batch()
    test_chat_request_boundaries()
    test_missing_llm_key_degrades_instead_of_crashing()
    test_public_report_error_does_not_leak()
    print("\n%s" % ("ALL DATA-INTEGRITY TESTS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
