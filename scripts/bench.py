"""Load measurement for SlimTrack. See docs/PERFORMANCE.md.

    python scripts/bench.py endpoints
    python scripts/bench.py concurrency --conc 20,50,100

Notes
-----
- Client and server share one machine, so throughput here is a floor, not a
  ceiling.
- The limiter must be out of the way for a throughput run:
  `RATE_LIMIT_PER_MINUTE=50000 docker compose up -d`.
- `urllib` raises HTTPError (a subclass of Exception) for 4xx/5xx. Counting
  those as successes once produced a fake 1067 QPS during a 429 storm; every
  path here records the status code separately.
"""
import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "http://127.0.0.1:12401"
UID = "demo_glp1"
SKIP = {"/chat", "/ai-health-report", "/exercise-advice", "/metrics"}


def call(path, timeout=20):
    """Return (latency_ms, status_or_error)."""
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
            r.read()
            return (time.perf_counter() - t0) * 1000, r.status
    except urllib.error.HTTPError as exc:
        return (time.perf_counter() - t0) * 1000, exc.code
    except Exception as exc:
        return (time.perf_counter() - t0) * 1000, type(exc).__name__


def concrete(path: str) -> str:
    return (path.replace("{user_id}", UID)
                .replace("{event_id}", "none")
                .replace("{username}", "probe_user"))


def cmd_endpoints(_args):
    with urllib.request.urlopen(BASE + "/openapi.json", timeout=15) as r:
        spec = json.load(r)

    rows = []
    for path, ops in spec["paths"].items():
        if "get" not in ops or path in SKIP:
            continue
        samples = [call(concrete(path)) for _ in range(5)]
        lat = sorted(s[0] for s in samples)
        rows.append((lat[2], lat[-1], samples[0][1], path))

    rows.sort(reverse=True)
    print(f"{'endpoint':52} {'p50':>9} {'p95':>9}  status")
    print("-" * 84)
    for p50, p95, status, path in rows:
        print(f"{path[:52]:52} {p50:8.1f}ms {p95:8.1f}ms  {status}")
    slow = [r for r in rows if r[0] > 20]
    print(f"\n{len(rows)} GET endpoints, {len(slow)} above 20ms")


def cmd_concurrency(args):
    concs = [int(c) for c in args.conc.split(",")]
    path = args.path
    print(f"{'conc':>5} {'reqs':>5} {'QPS':>7} {'p50':>8} {'p95':>8} {'p99':>8}  status")
    print("-" * 70)
    for conc in concs:
        n = conc * args.per
        t0 = time.perf_counter()
        with ThreadPoolExecutor(conc) as pool:
            results = list(pool.map(lambda _: call(path), range(n)))
        elapsed = time.perf_counter() - t0
        lat = sorted(r[0] for r in results)
        codes = {}
        for _, code in results:
            codes[code] = codes.get(code, 0) + 1
        print(f"{conc:>5} {n:>5} {n / elapsed:7.0f} {lat[n // 2]:7.1f}ms "
              f"{lat[min(int(n * .95), n - 1)]:7.1f}ms "
              f"{lat[min(int(n * .99), n - 1)]:7.1f}ms  {codes}")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("endpoints").set_defaults(func=cmd_endpoints)

    conc = sub.add_parser("concurrency")
    conc.add_argument("--conc", default="20,50,100")
    conc.add_argument("--per", type=int, default=5, help="每个并发档的请求倍数")
    conc.add_argument("--path", default=f"/api/v1/users/{UID}/snapshot")
    conc.set_defaults(func=cmd_concurrency)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
