"""Performance and resilience regressions.

Each check pins a property that was measured and fixed, so a later refactor
cannot silently undo it:
- assets are gzipped
- static assets carry stale-while-revalidate
- HEAD works on the HTML routes (uptime checks use it)
- startup warms storage, so the first user request is not paying for DDL
"""
import os
import statistics
import time
import urllib.error
import urllib.request

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def fetch(path, method="GET", headers=None):
    req = urllib.request.Request(BASE + path, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            # Return the HTTPMessage itself, not dict(...): a plain dict is
            # case-sensitive and "Content-Encoding" would never match "content-encoding".
            return r.status, r.headers, (r.read() if method != "HEAD" else b"")
    except urllib.error.HTTPError as exc:
        # 404 is a valid answer for optional pages such as /interview; return
        # the status instead of turning it into an uncaught exception.
        return exc.code, exc.headers, (exc.read() if method != "HEAD" else b"")


def test_compression():
    for path, ceiling in [("/SlimTrack_files/app.js", 100_000),
                          ("/SlimTrack_files/chart.umd.js", 110_000),
                          ("/", 60_000)]:
        status, headers, body = fetch(path, headers={"Accept-Encoding": "gzip"})
        encoding = headers.get("Content-Encoding", "")
        check(f"{path} 返回 gzip", status == 200 and "gzip" in encoding, encoding)
        check(f"{path} 压缩后 < {ceiling // 1000}KB", len(body) < ceiling, f"{len(body)}B")


def test_cache_policy():
    _, headers, _ = fetch("/SlimTrack_files/app.js")
    cc = headers.get("Cache-Control", "")
    check("静态资源允许过期后先用旧版", "stale-while-revalidate" in cc, cc)

    _, headers, _ = fetch("/")
    cc = headers.get("Cache-Control", "")
    check("HTML 必须每次校验", "no-cache" in cc, cc)


def test_head_support():
    for path in ("/",):
        status, _, _ = fetch(path, method="HEAD")
        check(f"HEAD {path} 可用", status == 200, status)

    # /interview and /demo.html are review material and are git-ignored; a clean
    # CI checkout legitimately has no page. They must answer 200 when shipped or
    # 404 when absent, never 500.
    for path in ("/interview", "/demo.html"):
        status, _, _ = fetch(path, method="HEAD")
        check(f"HEAD {path} 不返回 5xx", status in (200, 404), status)


def test_ready_latency():
    latencies = []
    for _ in range(5):
        t0 = time.perf_counter()
        status, _, _ = fetch("/ready")
        latencies.append((time.perf_counter() - t0) * 1000)
        if status != 200:
            check("ready 返回 200", False, status)
            return
    median = statistics.median(latencies)
    worst = max(latencies)
    # 冷启动若不预热，首个请求会包含建表/建索引，实测 300ms+
    check("ready 中位延迟 < 100ms", median < 100, f"{median:.0f}ms")
    check("ready 最慢 < 300ms", worst < 300, f"{worst:.0f}ms")


if __name__ == "__main__":
    test_compression()
    test_cache_policy()
    test_head_support()
    test_ready_latency()
    print("\n%s" % ("ALL PERFORMANCE CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    raise SystemExit(1 if FAILED else 0)
