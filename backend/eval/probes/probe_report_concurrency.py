"""Fire two identical report requests at the same time.

Expected: one 202 with a report_id and the other 202 with the *same* report_id.
If both got different ids, the tenant singleflight is broken. If one got 200
and the other 202, the first finished inside the sync window (also fine, but
the report was still generated once).

Usage:
    python backend/eval/probes/probe_report_concurrency.py [base_url]
"""
import json
import sys
import threading
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:12401"
USER = "admin"
PASSWORD = "AdminDemo@2026"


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


def main():
    status, login = call("POST", "/api/v2/auth/login", {"username": USER, "password": PASSWORD})
    assert status == 200, (status, login)
    token = login["access_token"]

    payload = {
        "detailed": True,
        "user_context": "double-click probe: verify one LLM call per tenant",
        "metrics": None,
        "base_report": None,
    }
    barrier = threading.Barrier(2)
    results = []
    lock = threading.Lock()

    def worker():
        barrier.wait(timeout=3)
        status, body = call("POST", "/api/v2/ai-health-report", payload, token)
        with lock:
            results.append((status, body.get("report_id"), body.get("status"), body.get("cached")))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    print(json.dumps(results, ensure_ascii=False))
    ids = {item[1] for item in results if item[1]}
    assert len(results) == 2, results
    assert len(ids) == 1, f"expected one shared report_id, got {ids}"


if __name__ == "__main__":
    main()
