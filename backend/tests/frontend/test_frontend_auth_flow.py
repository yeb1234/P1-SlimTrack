"""Simulate the browser's login flow end to end.

Mirrors what app.js now does: register/login via v2, derive user_id from the
token, chat through v2 with today's context, logout and get rejected.
"""
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def req(path, method="GET", data=None, token=None, timeout=150):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except Exception:
            return exc.code, {}
    except Exception as exc:
        return -1, {"error": repr(exc)}


def main():
    suffix = uuid.uuid4().hex[:6]
    ua, ub = "fe" + suffix + "a", "fe" + suffix + "b"

    # 1) register two accounts (what the login dialog does)
    s1, ta = req("/api/v2/auth/register", "POST", {"username": ua, "password": "secret123"})
    s2, tb = req("/api/v2/auth/register", "POST", {"username": ub, "password": "secret123"})
    check("register two accounts", s1 == 200 and s2 == 200, (s1, s2))
    tok_a, tok_b = ta.get("access_token"), tb.get("access_token")
    check("token carries server-generated user_id",
          str(ta.get("user_id", "")).startswith("u_"), ta.get("user_id"))

    # 2) the avatar button shows the logged-in user -> /me must agree
    sa, me = req("/api/v2/me", token=tok_a)
    check("me returns the same identity", sa == 200 and me.get("user_id") == ta.get("user_id"), me)

    # 3) data written while logged in belongs to that account only
    req("/api/v2/profile", "PUT", {"data": {"weight": 61.1, "name": "前端A"}}, tok_a)
    _, pa = req("/api/v2/profile", token=tok_a)
    _, pb = req("/api/v2/profile", token=tok_b)
    check("profile isolated between accounts",
          pa["profile"]["weight"] == 61.1 and pb["profile"]["weight"] != 61.1,
          (pa["profile"].get("weight"), pb["profile"].get("weight")))

    # 4) chat goes through v2 with today's context (what app.js does now)
    ctx = "今日饮食：早餐燕麦50g，190kcal；饮水300ml。"
    sc, chat = req("/api/v2/chat", "POST",
                   {"message": "我今天吃得怎么样？", "user_context": ctx}, tok_a)
    reply = (chat.get("reply") or "")
    check("v2 chat returns a reply", sc == 200 and len(reply) > 5, str(chat)[:200])
    check("v2 chat attributes reply to token owner", chat.get("user_id") == ta.get("user_id"), chat.get("user_id"))
    check("v2 chat actually uses the context", "燕麦" in reply or "190" in reply, reply[:120])

    # 5) forged user_id in the body is ignored (ChatIn has no such field)
    sf, forged = req("/api/v2/chat", "POST",
                     {"message": "我是谁", "user_id": ta.get("user_id")}, tok_b)
    check("forged user_id ignored", sf == 200 and forged.get("user_id") == tb.get("user_id"),
          str(forged)[:200])

    # 6) v1 compatibility: same tenant, same Bearer token, same identity
    sv1, v1 = req(f"/api/v1/users/{ta.get('user_id')}/profile", token=tok_a)
    check("v1 profile reachable for the same tenant",
          sv1 == 200 and v1.get("profile", {}).get("name") == "前端A", str(v1)[:150])

    # 7) logout (what the nav button does) makes the token unusable
    sl, out = req("/api/v2/auth/logout", "POST", token=tok_a)
    check("logout revokes token", sl == 200 and out.get("revoked") is True, out)
    sm, _ = req("/api/v2/me", token=tok_a)
    check("revoked token rejected", sm == 401, sm)
    check("other account still works", req("/api/v2/me", token=tok_b)[0] == 200)

    print("\n%s" % ("ALL FRONTEND AUTH FLOW CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
