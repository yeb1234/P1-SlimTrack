"""Scenario library tests.

Covers the API contract (confirm guard, unknown id) and — more importantly —
that the loaded data actually produces the intended insight in the MCP layer.
A scenario that loads but diagnoses the wrong thing is worse than none.
"""
import json
import logging
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, ".")
logging.getLogger("httpx").setLevel(logging.WARNING)

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def request(path, method="GET", data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(BASE + path, data=body,
                                 headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except Exception:
            return exc.code, {}
    except Exception as exc:
        return -1, {"error": repr(exc)}


def test_catalog():
    status, body = request("/api/v1/demos")
    check("catalog responds", status == 200, status)
    demos = body.get("demos", [])
    check("catalog has 4 scenarios", len(demos) == 4, len(demos))
    ids = {d["id"] for d in demos}
    check("expected scenario ids",
          ids == {"glp1", "cgm", "recomp", "sleep_stress"}, ids)
    check("every scenario has hooks", all(d.get("hooks") for d in demos))
    check("every scenario has insights", all(d.get("insights") for d in demos))


def test_demo1_window_is_rolling():
    """The admin Demo1 story must not freeze on the day it was authored."""
    from datetime import datetime, timedelta, timezone
    from backend.domain.scenarios import build_scenario

    today = datetime.now(timezone(timedelta(hours=8))).date()
    data = build_scenario("demo1")
    weights = data["weights"]

    check("demo1 has 20 weekly points", len(weights) == 20, len(weights))
    check("demo1 latest weight is today", weights[-1][0] == today.isoformat(),
          weights[-1][0])
    check("demo1 oldest weight is 19 weeks back",
          weights[0][0] == (today - timedelta(days=19 * 7)).isoformat(),
          weights[0][0])


def test_guards():
    status, _ = request("/api/v1/demos/glp1/load", "POST", {"user_id": "guard_probe"})
    check("load requires confirm=true", status == 400, status)

    status, _ = request("/api/v1/demos/does_not_exist/load", "POST",
                        {"user_id": "guard_probe", "confirm": True})
    check("unknown scenario returns 404", status == 404, status)


def test_loads():
    for demo, tag in [("glp1", "GLP-1"), ("cgm", "CGM"), ("recomp", "增肌减脂"),
                      ("sleep_stress", "睡眠压力")]:
        uid = f"scn_{demo}"
        status, body = request(f"/api/v1/demos/{demo}/load", "POST",
                               {"user_id": uid, "confirm": True})
        check(f"{tag} loads", status == 200, status)
        if status != 200:
            continue
        check(f"{tag} has 14 days", body.get("days") == 14, body.get("days"))
        check(f"{tag} has meals", (body.get("meals") or 0) >= 40, body.get("meals"))
        check(f"{tag} has sleeps", body.get("sleeps") == 14, body.get("sleeps"))

        # the loaded data must be visible through the normal read APIs
        status, summary = request(f"/nutrition-summary?user_id={uid}")
        check(f"{tag} nutrition readable",
              status == 200 and summary.get("daily_summary", {}).get("kcal", 0) > 0,
              summary.get("daily_summary"))
        status, snap = request(f"/api/v1/users/{uid}/snapshot")
        check(f"{tag} profile readable",
              status == 200 and snap.get("snapshot", {}).get("body_state", {}).get("current_weight_kg"),
              status)


def test_insights():
    """The whole point of scenarios: the agent should reach the intended verdict."""
    from backend.mcp_server import service as S

    dx = S.diagnose_plateau("scn_glp1", 30)
    check("GLP-1 diagnosed as losing too fast", dx.verdict == "下降过快", dx.verdict)
    check("GLP-1 advice mentions protein", any("蛋白质" in a for a in dx.actions), dx.actions)

    protein = S.build_protein_distribution("scn_glp1", S.days_ago(0))
    check("GLP-1 protein is under half of target",
          protein.target_g and protein.total_g < protein.target_g * 0.6,
          f"{protein.total_g}/{protein.target_g}")

    glucose = S.build_glucose_context("scn_cgm", 14)
    check("CGM has readings", glucose.reading_count > 0, glucose.reading_count)
    check("CGM flags post-lunch spike", any("午餐后" in f for f in glucose.flags), glucose.flags)

    training = S.build_training_load("scn_recomp", 14)
    check("recomp has strength sessions", training.sessions >= 6, training.sessions)
    dx2 = S.diagnose_plateau("scn_recomp", 30)
    check("recomp diagnosed as plateau", dx2.verdict == "真平台期", dx2.verdict)
    check("recomp top cause is calorie surplus",
          dx2.causes and dx2.causes[0]["factor"] == "热量缺口不存在",
          [c["factor"] for c in dx2.causes])

    recovery = S.build_recovery_status("scn_sleep_stress", 14)
    check("sleep_stress shows short sleep",
          recovery.average_sleep_hours < 6.5, recovery.average_sleep_hours)
    check("sleep_stress has HRV", recovery.average_hrv_ms is not None, recovery.average_hrv_ms)
    dx3 = S.diagnose_plateau("scn_sleep_stress", 30)
    check("sleep_stress diagnosed as plateau", dx3.verdict == "真平台期", dx3.verdict)
    check("sleep_stress top cause is sleep",
          dx3.causes and dx3.causes[0]["factor"] == "睡眠不足",
          [c["factor"] for c in dx3.causes])


if __name__ == "__main__":
    test_catalog()
    test_demo1_window_is_rolling()
    test_guards()
    test_loads()
    test_insights()
    print("\n%s" % ("ALL SCENARIO CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
