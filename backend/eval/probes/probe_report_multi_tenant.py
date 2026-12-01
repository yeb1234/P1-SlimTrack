"""Two different tenants generate a report at the same time.

Expected: two distinct report_ids, both complete (or accepted for polling),
and the worker ceiling still holds. This is the cross-tenant probe; the
single-tenant double-click probe is in probe_report_concurrency.py.
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:12401"
ACCOUNTS = (("demo_a", "secret123"), ("demo_b", "secret123"))


def call(method, path, data=None, token=None, timeout=30):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except Exception:
            return exc.code, {}


def login(username, password):
    status, body = call("POST", "/api/v2/auth/login", {"username": username, "password": password})
    assert status == 200, (username, status, body)
    return body["access_token"], body["user_id"]


def main():
    tokens = {}
    for username, password in ACCOUNTS:
        token, uid = login(username, password)
        tokens[username] = (token, uid)

    results = []
    lock = threading.Lock()

    def worker(username):
        token, uid = tokens[username]
        payload = {
            "detailed": False,
            "user_context": f"tenant probe {username} {uid}",
            "metrics": None,
            "base_report": None,
        }
        status, body = call("POST", "/api/v2/ai-health-report", payload, token)
        with lock:
            results.append({
                "username": username,
                "http": status,
                "status": body.get("status"),
                "report_id": body.get("report_id"),
                "report_len": len(body.get("report") or ""),
                "error": body.get("error") or body.get("detail"),
            })

    threads = [threading.Thread(target=worker, args=(name,)) for name, _ in ACCOUNTS]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=45)

    print(json.dumps(results, ensure_ascii=False, indent=2))
    ids = [r["report_id"] for r in results if r["report_id"]]
    assert len(results) == 2, results
    assert len(ids) == 2 and len(set(ids)) == 2, f"tenants shared a report job: {ids}"

    # If both were accepted asynchronously, poll until done or timeout.
    deadline = time.time() + 90
    while time.time() < deadline:
        pending = [r for r in results if r["status"] in ("queued", "running")]
        if not pending:
            break
        time.sleep(2)
        for r in pending:
            token, _ = tokens[r["username"]]
            status, body = call("GET", f"/api/v2/ai-health-report/{r['report_id']}", token=token)
            if status == 200:
                r["status"] = body.get("status")
                r["report_len"] = len(body.get("report") or "")
                r["error"] = body.get("error")

    print("final:", json.dumps(results, ensure_ascii=False, indent=2))
    assert all(r["status"] == "done" for r in results), results
    assert all(r["report_len"] > 0 for r in results), results


if __name__ == "__main__":
    main()
