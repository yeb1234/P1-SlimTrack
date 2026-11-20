"""Concurrency contract tests for the report coordinator.

These use fake loaders, so they do not spend LLM quota or touch Postgres. They
encode the four properties the API relies on:

1. identical tenant+data requests share one execution (singleflight),
2. different tenants can run in parallel but never beyond the worker ceiling,
3. one tenant cannot occupy more than one active report slot,
4. the admission queue has a hard ceiling and rejects overflow immediately.
"""

import threading
import time

from backend.report_service import (
    ReportBusy,
    ReportCoordinator,
    ReportQueueFull,
)


def _expect(exc_type, fn):
    try:
        fn()
    except exc_type:
        return
    raise AssertionError(f"expected {exc_type.__name__}")


def _sig(prefix: str) -> str:
    return f"{prefix}-{time.time_ns()}"


def test_identical_requests_share_one_loader():
    coord = ReportCoordinator(max_workers=2, queue_max=2)
    calls = 0
    calls_lock = threading.Lock()
    barrier = threading.Barrier(2)

    def loader():
        nonlocal calls
        with calls_lock:
            calls += 1
        time.sleep(0.5)
        return "same report"

    results = []
    errors = []
    signature = _sig("same")

    def worker():
        try:
            barrier.wait(timeout=3)
            results.append(coord.submit("tenant-a", signature, loader, wait_seconds=4))
        except Exception as exc:  # pragma: no cover - surfaced by assertion
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=6)
    coord.shutdown()

    assert not errors, [repr(e) for e in errors]
    assert calls == 1, "double-click must not call the LLM twice"
    assert len(results) == 2
    assert all(r["status"] == "done" and r["report"] == "same report" for r in results)


def test_global_worker_ceiling_is_respected():
    coord = ReportCoordinator(max_workers=2, queue_max=4)
    state = {"active": 0, "max_active": 0}
    state_lock = threading.Lock()

    def loader():
        with state_lock:
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
        time.sleep(0.4)
        with state_lock:
            state["active"] -= 1
        return "report"

    results = []
    lock = threading.Lock()

    def worker(uid):
        result = coord.submit(uid, _sig(uid), loader, wait_seconds=5)
        with lock:
            results.append(result)

    threads = [threading.Thread(target=worker, args=(f"tenant-{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=8)
    coord.shutdown()

    assert len(results) == 4
    assert all(r["status"] == "done" for r in results)
    assert state["max_active"] <= 2, "worker ceiling must bound actual LLM calls"


def test_one_tenant_gets_one_active_slot():
    coord = ReportCoordinator(max_workers=2, queue_max=2)
    started = threading.Event()
    release = threading.Event()

    def slow_loader():
        started.set()
        release.wait(timeout=3)
        return "report"

    first = coord.submit("tenant-a", _sig("first"), slow_loader, wait_seconds=0)
    assert first["status"] in ("queued", "running")
    started.wait(timeout=5)

    _expect(
        ReportBusy,
        lambda: coord.submit("tenant-a", _sig("second"), lambda: "other", wait_seconds=0),
    )

    release.set()
    coord.shutdown()


def test_queue_overflow_is_rejected_immediately():
    coord = ReportCoordinator(max_workers=1, queue_max=1)
    release = threading.Event()

    def slow_loader():
        release.wait(timeout=3)
        return "report"

    first = coord.submit("tenant-a", _sig("a"), slow_loader, wait_seconds=0)
    second = coord.submit("tenant-b", _sig("b"), slow_loader, wait_seconds=0)
    assert first["status"] in ("queued", "running")
    assert second["status"] in ("queued", "running")

    _expect(
        ReportQueueFull,
        lambda: coord.submit("tenant-c", _sig("c"), lambda: "third", wait_seconds=0),
    )

    release.set()
    coord.shutdown()


def test_cache_hit_skips_loader():
    coord = ReportCoordinator(max_workers=2, queue_max=2)
    calls = 0

    def loader():
        nonlocal calls
        calls += 1
        return "cached report"

    signature = _sig("cache")
    first = coord.submit("tenant-cache", signature, loader, wait_seconds=3)
    second = coord.submit("tenant-cache", signature, loader, wait_seconds=3)
    coord.shutdown()

    assert first["status"] == "done"
    assert second["status"] == "done"
    assert second["cached"] is True
    assert calls == 1


if __name__ == "__main__":
    for test in (
        test_identical_requests_share_one_loader,
        test_global_worker_ceiling_is_respected,
        test_one_tenant_gets_one_active_slot,
        test_queue_overflow_is_rejected_immediately,
        test_cache_hit_skips_loader,
    ):
        test()
        print(f"PASS {test.__name__}")
