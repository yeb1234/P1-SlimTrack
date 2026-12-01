"""Live Langfuse coverage probe for the shared v4 instance.

This is intentionally *not* part of the fast/isolated pytest suite: it needs a
running SlimTrack API and a reachable Langfuse server. Run it from the host:

    python backend/eval/probes/probe_langfuse.py

It exercises the three trace families the product claims to emit and checks
their parent/child shape through the v2 observation API:

    chat.turn -> llm.chat
    chat.turn -> tool.web_search -> llm.chat
    report.generate -> llm.report

The probe creates one throw-away tenant (``traceprobe_<uuid>``) so it never
depends on demo data. It does not delete Langfuse observations; observations
are the evidence being verified.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from backend.core.config import (  # noqa: E402
    LANGFUSE_BASE_URL,
    LANGFUSE_PUBLIC_KEY,
    LANGFUSE_SECRET_KEY,
)

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
UID = "traceprobe_" + uuid.uuid4().hex[:8]
RESULTS = {"pass": 0, "fail": 0, "skip": 0}


def _check(name: str, condition: bool, detail: str = "") -> bool:
    if condition:
        RESULTS["pass"] += 1
        print(f"PASS {name}" + (f" ({detail})" if detail else ""))
        return True
    RESULTS["fail"] += 1
    print(f"FAIL {name}" + (f": {detail}" if detail else ""))
    return False


def _request(path: str, body: dict | None = None, timeout: int = 150):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except Exception:
            return exc.code, {}
    except Exception as exc:  # noqa: BLE001 - probe reports, does not raise
        return -1, {"error": repr(exc)}


def _langfuse_observations(limit: int = 100) -> list[dict]:
    if not (LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY):
        return []
    token = base64.b64encode(
        f"{LANGFUSE_PUBLIC_KEY}:{LANGFUSE_SECRET_KEY}".encode()
    ).decode()
    req = urllib.request.Request(
        f"{LANGFUSE_BASE_URL}/api/public/v2/observations?limit={limit}",
        headers={"Authorization": f"Basic {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.load(resp)
        return payload.get("data") or []
    except Exception as exc:  # noqa: BLE001
        print(f"SKIP Langfuse query unavailable: {type(exc).__name__}: {exc}")
        return []


def _wait_for(predicate, seconds: int = 35):
    deadline = time.time() + seconds
    last = []
    while time.time() < deadline:
        last = _langfuse_observations()
        if predicate(last):
            return last
        time.sleep(2)
    return last


def _by_trace(observations: list[dict], user_id: str, name: str) -> list[dict]:
    rows = [
        row for row in observations
        if row.get("userId") == user_id and row.get("name") == name
    ]
    # newest first; the API already returns newest-first.
    return rows


def _run_chat(message: str) -> tuple[int, dict]:
    return _request("/chat", {"user_id": UID, "message": message})


def _run_report() -> tuple[int, dict]:
    status, body = _request("/ai-health-report", {
        "user_id": UID,
        "detailed": False,
        "metrics": {"weight": 70.4, "goal_weight": 68.0},
        "user_context": "probe: 今日饮食 燕麦50g，饮水300ml。",
    }, timeout=180)
    report_id = body.get("report_id")
    if status == 202 and report_id:
        deadline = time.time() + 180
        while time.time() < deadline:
            time.sleep(3)
            poll_status, poll_body = _request(f"/ai-health-report/{report_id}")
            if poll_status in (200, 404) and poll_body.get("status") in ("done", "failed"):
                return poll_status, poll_body
            if poll_status == 200 and poll_body.get("report"):
                return poll_status, poll_body
        return -1, {"error": "report poll timeout", "report_id": report_id}
    return status, body


def main() -> int:
    print(f"probe user={UID}")
    print(f"api={BASE} langfuse={LANGFUSE_BASE_URL}")

    if not (LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY):
        print("SKIP Langfuse keys are not configured")
        return 0

    status, ready = _request("/ready")
    tracing_status = (ready or {}).get("tracing") or {}
    _check("api ready", status == 200 and ready.get("status") == "ready",
           f"status={status}")
    _check("langfuse enabled", tracing_status.get("enabled") is True,
           str(tracing_status.get("enabled")))
    _check("langfuse auth_ok", tracing_status.get("auth_ok") is True,
           str(tracing_status.get("last_error") or "ok"))

    # 1) plain chat: chat.turn -> llm.chat
    status, chat = _run_chat("用一句话说明减脂期早餐怎么吃。")
    _check("chat reply", status == 200 and bool(chat.get("reply"))
           and not chat.get("degraded"), f"status={status}")

    # 2) search chat: chat.turn -> tool.web_search -> llm.chat
    status, search_chat = _run_chat("搜索一下深圳今天的天气，并给一句户外建议。")
    _check("search chat reply", status == 200 and bool(search_chat.get("reply")),
           f"status={status} sources={len(search_chat.get('sources') or [])}")

    # 3) report: report.generate -> llm.report
    status, report = _run_report()
    _check("report finished", status in (200, 202) and
           (bool(report.get("report")) or report.get("status") in ("done", "queued", "running")),
           f"status={status} state={report.get('status') or 'inline'}")

    # Wait for OTel export. Names are enough for a first pass; then verify
    # parent/child links trace by trace.
    observations = _wait_for(
        lambda rows: (
            len(_by_trace(rows, UID, "chat.turn")) >= 2
            and len(_by_trace(rows, UID, "llm.chat")) >= 2
            and len(_by_trace(rows, UID, "tool.web_search")) >= 1
            and len(_by_trace(rows, UID, "report.generate")) >= 1
            and len(_by_trace(rows, UID, "llm.report")) >= 1
        )
    )

    chat_roots = _by_trace(observations, UID, "chat.turn")
    chat_gens = _by_trace(observations, UID, "llm.chat")
    search_spans = _by_trace(observations, UID, "tool.web_search")
    report_roots = _by_trace(observations, UID, "report.generate")
    report_gens = _by_trace(observations, UID, "llm.report")

    _check("chat.turn emitted", len(chat_roots) >= 2, f"count={len(chat_roots)}")
    _check("llm.chat emitted", len(chat_gens) >= 2, f"count={len(chat_gens)}")
    _check("tool.web_search emitted", len(search_spans) >= 1, f"count={len(search_spans)}")
    _check("report.generate emitted", len(report_roots) >= 1, f"count={len(report_roots)}")
    _check("llm.report emitted", len(report_gens) >= 1, f"count={len(report_gens)}")

    # Group by trace and check that each root owns its expected child.
    roots_by_trace = {row["traceId"]: row for row in chat_roots}
    for trace_id, root in roots_by_trace.items():
        children = [row for row in chat_gens if row.get("traceId") == trace_id]
        if not children:
            continue
        _check(
            f"chat child parent {trace_id[:8]}",
            all(child.get("parentObservationId") == root.get("id") for child in children),
            f"root={root.get('id')} children={len(children)}",
        )
        _check(
            f"chat root is root {trace_id[:8]}",
            root.get("isRootObservation") is True,
            str(root.get("isRootObservation")),
        )

    search_trace = (search_spans[0].get("traceId") if search_spans else None)
    if search_trace:
        root = roots_by_trace.get(search_trace)
        _check("search span has chat root", root is not None, str(search_trace))
        if root:
            _check(
                "search span parent",
                search_spans[0].get("parentObservationId") == root.get("id"),
                f"root={root.get('id')}",
            )
            search_gens = [row for row in chat_gens if row.get("traceId") == search_trace]
            _check("search turn has llm.chat", len(search_gens) >= 1,
                   f"count={len(search_gens)}")

    if report_roots and report_gens:
        report_root = report_roots[0]
        report_trace = report_root.get("traceId")
        report_children = [row for row in report_gens if row.get("traceId") == report_trace]
        _check("report child parent",
               bool(report_children) and
               all(child.get("parentObservationId") == report_root.get("id")
                   for child in report_children),
               f"root={report_root.get('id')} children={len(report_children)}")
        _check("report root is root", report_root.get("isRootObservation") is True,
               str(report_root.get("isRootObservation")))

    # Environment and tenant are the dimensions used in the shared UI.
    # Resolve the probe's trace ids first: filtering by userId alone would make
    # the "user id attached" assertion tautological.
    probe_trace_ids = {
        row.get("traceId")
        for row in chat_roots + chat_gens + search_spans + report_roots + report_gens
        if row.get("traceId")
    }
    probe_rows = [
        row for row in observations if row.get("traceId") in probe_trace_ids
    ]
    _check("environment is p1-local",
           bool(probe_rows) and all(row.get("environment") == "p1-local"
                                    for row in probe_rows),
           "all probe rows")
    _check("user id attached",
           bool(probe_rows) and all(row.get("userId") == UID for row in probe_rows),
           f"rows={len(probe_rows)}")

    print(f"\npass={RESULTS['pass']} fail={RESULTS['fail']} skip={RESULTS['skip']}")
    return 1 if RESULTS["fail"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
