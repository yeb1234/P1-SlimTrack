"""Live LLM smoke test against the real provider.

Skips (does not fail) when the provider is rate limited — that's an external
condition, not a product defect.
"""
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
UID = "llm_" + uuid.uuid4().hex[:6]
RESULTS = {"pass": 0, "fail": 0, "skip": 0}


def post(path, data, timeout=150):
    body = json.dumps(data).encode()
    req = urllib.request.Request(BASE + path, data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except Exception:
            return exc.code, {}
    except Exception as exc:
        return -1, {"error": repr(exc)}


def judge(name, status, body, field):
    text = (body.get(field) or "")
    # The API degrades to 200 + a friendly sentence when the provider fails, so
    # status alone cannot identify a provider problem.
    limited = (status == 503 or "AI 服务暂时不可用" in str(body)
               or "rate limit" in str(body).lower() or "TPM" in str(body))
    if status == 200 and text and "AI 服务暂时不可用" not in text:
        RESULTS["pass"] += 1
        print(f"PASS {name}: {text[:100].replace(chr(10), ' ')}...")
        return True
    if limited:
        RESULTS["skip"] += 1
        print(f"SKIP {name}: provider unavailable / rate limited (status={status})")
        return False
    RESULTS["fail"] += 1
    print(f"FAIL {name}: status={status} body={str(body)[:200]}")
    return False


def main():
    print(f"llm user={UID}\n")

    # 1) plain chat
    s, b = post("/chat", {"user_id": UID, "message": "用两句话说明减脂期早餐怎么吃。"})
    judge("chat/simple", s, b, "reply")

    # 2) detailed mode (should pick the larger token budget)
    s, b = post("/chat", {"user_id": UID, "message": "请详细分析我今天的饮食结构并给具体方案"})
    judge("chat/detailed", s, b, "reply")

    # 3) with today's context injected
    ctx = "今日饮食：早餐 燕麦50g 190kcal；饮水 300ml。目标摄入 1850kcal。"
    s, b = post("/chat", {"user_id": UID,
                          "message": "我今天吃得怎么样？",
                          "user_context": ctx,
                          "metrics": {"weight": 70.4}})
    judge("chat/with-context", s, b, "reply")

    # 4) health report
    s, b = post("/ai-health-report", {"user_id": UID, "detailed": False,
                                      "user_context": ctx,
                                      "metrics": {"weight": 70.4, "goal_weight": 68.0}})
    judge("ai-health-report", s, b, "report")

    # The footer must come from the server, so this checks the real endpoint
    # rather than the string helper.
    if s == 200 and b.get("report"):
        from backend.disclaimer import DISCLAIMER_REPORT
        count = b["report"].count(DISCLAIMER_REPORT)
        ok = count == 1
        print(f"{'PASS' if ok else 'FAIL'} health-report/disclaimer (出现 {count} 次)")
        RESULTS["pass" if ok else "fail"] += 1

    # 5) exercise advice
    s, b = post("/exercise-advice", {"user_id": UID})
    judge("exercise-advice", s, b, "advice")

    print(f"\npass={RESULTS['pass']} fail={RESULTS['fail']} skip={RESULTS['skip']}")
    sys.exit(1 if RESULTS["fail"] else 0)


if __name__ == "__main__":
    main()
