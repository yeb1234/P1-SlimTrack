#!/usr/bin/env python
"""One-command test runner.

    python run_tests.py            # everything except live-LLM suites
    python run_tests.py --llm      # include live LLM calls
    python run_tests.py --only mcp # only suites whose name matches

Checks dependencies first (Postgres / Redis / backend) and tells you exactly
what is missing instead of failing 12 times in a row.
"""

import argparse
import os
import socket
import subprocess
import sys
import time
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

# 业务栈固定端口（docker-compose.yml）：测试不得落到这些目标上。
# 新端口表：web 12301 / API 12401 / PG 12501 / Redis 12601 / monitor 12701；
# 容器内 app 仍监听 8001（内部端口，不是宿主业务入口）。
BUSINESS_DB_PORTS = {12501}
BUSINESS_REDIS_PORTS = {12601}
BUSINESS_APP_PORTS = {12401}
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}
DEFAULT_BASE_URL = "http://127.0.0.1:12401"

# (label, script, needs_backend, needs_llm, timeout_seconds)
SUITES = [
    ("存储抽象与 L1 缓存", "backend/tests/db/test_storage_cache.py", False, False, 120),
    ("PostgreSQL 与 RLS", "backend/tests/db/test_postgres.py", False, False, 120),
    ("Redis 三角色", "backend/tests/db/test_redis_cache.py", False, False, 120),
    ("数据完整性", "backend/tests/api/test_data_integrity.py", False, False, 180),
    ("对话日志", "backend/tests/db/test_conversation.py", False, False, 180),
    ("场景库", "backend/tests/domain/test_scenarios.py", True, False, 300),
    ("天气与户外适宜度", "backend/tests/domain/test_weather.py", False, False, 120),
    ("食物与运动参考数据", "backend/tests/domain/test_reference_data.py", False, False, 120),
    ("免责声明", "backend/tests/domain/test_disclaimer.py", False, False, 120),
    ("性能与稳定性", "backend/tests/integration/test_performance.py", True, False, 180),
    ("多租户隔离与配额", "backend/tests/api/test_multi_tenant.py", True, False, 300),
    ("管理端租户操作", "backend/tests/api/test_admin.py", True, False, 300),
    ("数据库迁移状态", "backend/tests/db/test_migrations.py", False, False, 120),
    ("提示词版本管理", "backend/tests/db/test_content_versions.py", False, False, 120),
    ("敏感问题 HITL", "backend/tests/agent/test_hitl.py", False, False, 120),
    ("请求日志", "backend/tests/core/test_logging.py", False, False, 180),
    ("Langfuse 追踪契约", "backend/tests/core/test_tracing.py", False, False, 180),
    ("v2 鉴权隔离", "backend/tests/api/test_v2_auth.py", False, False, 120),
    ("安全中间件", "backend/tests/api/test_security.py", False, False, 120),
    ("产品版本", "backend/tests/api/test_version.py", False, False, 60),
    ("容器端到端", "backend/tests/integration/test_e2e_container.py", True, False, 120),
    ("MCP v2 结构与行为", "backend/tests/integration/test_mcp_tools.py", True, False, 180),
    ("MCP stdio 协议", "backend/tests/integration/test_mcp_stdio.py", True, False, 180),
    ("全端点探测", "backend/eval/probes/probe_endpoints.py", True, False, 180),
    ("并发写入", "backend/tests/integration/test_concurrency.py", True, False, 240),
    # 以下两套由并行分支补充实现；文件暂缺时本轮会失败，属预期。
    ("注册空白档案", "backend/tests/db/test_registration_blank.py", True, False, 180),
    ("MCP 工具调用日志", "backend/tests/integration/test_mcp_tool_logging.py", True, False, 180),
    # Needs a live model for the chat step -> only runs with --llm.
    ("前端登录流程", "backend/tests/frontend/test_frontend_auth_flow.py", True, True, 400),
    ("话题边界", "backend/tests/agent/test_topic_scope.py", True, True, 600),
    ("真实 LLM 全功能", "backend/tests/agent/test_llm_live.py", True, True, 900),
]


def _tcp_open(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _split_url(url: str) -> tuple[str, "int | None", str]:
    try:
        p = urlparse(url)
        return p.hostname or "", p.port, (p.path or "").lstrip("/")
    except Exception:
        return "", None, ""


def business_violations(base_url: str) -> list[str]:
    """Return targets that still point at the business stack (empty = isolated)."""
    violations: list[str] = []
    inside_test_stack = os.getenv("SLIMTRACK_TEST_STACK", "").lower() in ("1", "true", "yes")

    for key in ("DATABASE_URL", "DATABASE_ADMIN_URL"):
        url = os.environ.get(key, "")
        if not url:
            continue
        host, port, db = _split_url(url)
        if port in BUSINESS_DB_PORTS:
            violations.append(f"{key} 指向业务库（{host}:{port}/{db or '?'}）")

    redis_url = os.environ.get("REDIS_URL", "")
    if redis_url:
        host, port, _ = _split_url(redis_url)
        if port in BUSINESS_REDIS_PORTS:
            violations.append(f"REDIS_URL 指向业务 Redis（{host}:{port}）")

    host, port, _ = _split_url(base_url)
    # 容器内自测时 127.0.0.1:8001 就是本地测试进程；只有在测试栈标记之外、
    # 且指向宿主业务入口 12401 时才判为业务实例。
    if not inside_test_stack and host in _LOCAL_HOSTS and port in BUSINESS_APP_PORTS:
        violations.append(f"BASE_URL 指向业务实例（{base_url}）")
    return violations


def check_environment(base_url: str) -> list[str]:
    """Return a list of human-readable problems (empty = all good)."""
    sys.path.insert(0, ROOT)
    from backend.core.config import DATABASE_URL, REDIS_URL

    problems: list[str] = []

    db_ok = False
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
            db_ok = True
    except Exception as exc:
        problems.append(f"PostgreSQL 不可用（{DATABASE_URL}）：{str(exc)[:120]}")
    if not db_ok:
        print("  提示：docker compose --project-directory . -f deploy/compose/docker-compose.test.yml up -d --build")

    try:
        import redis
        redis.from_url(REDIS_URL, socket_connect_timeout=2).ping()
    except Exception as exc:
        problems.append(f"Redis 不可用（{REDIS_URL}）：{str(exc)[:120]}")
        print("  提示：docker compose --project-directory . -f deploy/compose/docker-compose.test.yml up -d redis")

    host, port, _ = _split_url(base_url)
    if not port or not _tcp_open(host or "127.0.0.1", port):
        problems.append(f"后端未监听 {base_url}")
        print("  提示：docker compose --project-directory . -f deploy/compose/docker-compose.test.yml up -d --build")

    return problems


def reset_rate_limits() -> None:
    """Clear the distributed rate-limit counters between suites.

    Without this, suites that register accounts share one 10/min quota and the
    later ones fail with 429 — which looks like a product bug but is a test
    isolation problem. Only `slimtrack:rl:*` is touched; cached data stays.
    """
    try:
        sys.path.insert(0, ROOT)
        import redis
        from backend.core.config import REDIS_URL
        client = redis.from_url(REDIS_URL, socket_connect_timeout=2, socket_timeout=2)
        for key in client.scan_iter("slimtrack:rl:*", count=200):
            client.delete(key)
    except Exception:
        pass


def run_suite(label: str, script: str, timeout: int, verbose: bool,
              child_env: dict[str, str]) -> tuple[str, float, str]:
    started = time.time()
    try:
        proc = subprocess.run(
            [PY, script], cwd=ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, env=child_env,
        )
        elapsed = time.time() - started
        output = (proc.stdout or "") + (proc.stderr or "")
        return ("PASS" if proc.returncode == 0 else "FAIL"), elapsed, output
    except subprocess.TimeoutExpired:
        return "TIMEOUT", time.time() - started, f"超过 {timeout}s 未结束"
    except Exception as exc:
        return "ERROR", time.time() - started, repr(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="SlimTrack test runner")
    parser.add_argument("--llm", action="store_true", help="包含真实 LLM 调用（慢，可能限流）")
    parser.add_argument("--only", default="", help="只跑名称包含该关键字的套件")
    parser.add_argument("--verbose", action="store_true", help="失败时打印更多输出")
    parser.add_argument("--base-url", default=os.getenv("SLIMTRACK_BASE_URL", ""),
                        help="后端实例地址，默认 " + DEFAULT_BASE_URL)
    parser.add_argument("--allow-business", action="store_true",
                        help="明知指向业务库/业务实例仍强制执行（危险，默认拒绝）")
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    base_url = args.base_url or os.getenv("SLIMTRACK_BASE_URL") or DEFAULT_BASE_URL

    # 安全护栏：默认拒绝在业务库 / 业务实例上执行。
    violations = business_violations(base_url)
    if violations:
        if args.allow_business:
            print("⚠ --allow-business：已显式放行以下业务目标：")
            for v in violations:
                print(f"  ! {v}")
        else:
            print("检测到业务库/业务实例，已中止；确认要跑请加 --allow-business")
            for v in violations:
                print(f"  ✗ {v}")
            return 3

    selected = [
        s for s in SUITES
        if (args.llm or not s[3])
        and (not args.only or args.only.lower() in s[0].lower() or args.only.lower() in s[1].lower())
    ]
    if not selected:
        print("没有匹配的测试套件")
        return 1

    print("=" * 68)
    print("SlimTrack 测试总览")
    print("=" * 68)
    print("检查依赖 ...")
    problems = check_environment(base_url)
    if problems:
        for p in problems:
            print(f"  ✗ {p}")
        print("\n依赖未就绪，已中止。先修好上面几项再跑。")
        return 2
    print("  ✓ PostgreSQL / Redis / 后端 均可用\n")

    # 子进程环境：显式把测试栈连接信息注入各套件，避免回落到本机默认地址。
    child_env = os.environ.copy()
    child_env["SLIMTRACK_BASE_URL"] = base_url
    # Tests now live under backend/tests/<layer>/; keep the repository root on
    # the import path even when a test is launched directly from its folder.
    child_env["PYTHONPATH"] = ROOT + os.pathsep + child_env.get("PYTHONPATH", "")
    for key in ("DATABASE_URL", "DATABASE_ADMIN_URL", "REDIS_URL"):
        val = os.environ.get(key)
        if val:
            child_env[key] = val

    results = []
    total_started = time.time()
    for idx, (label, script, _needs_backend, _needs_llm, timeout) in enumerate(selected, 1):
        reset_rate_limits()
        prefix = f"[{idx}/{len(selected)}] {label}"
        print(f"{prefix} ", end="", flush=True)
        status, elapsed, output = run_suite(label, script, timeout, args.verbose, child_env)
        dots = "." * max(2, 46 - len(prefix))
        print(f"{dots} {status} ({elapsed:.1f}s)")
        results.append((label, status, elapsed, output))

    failed = [r for r in results if r[1] != "PASS"]
    for label, status, elapsed, output in failed:
        print("\n" + "-" * 68)
        print(f"{label} -> {status}")
        print("-" * 68)
        tail = output.strip().splitlines()[-25:]
        print("\n".join(tail) if tail else "(无输出)")

    total = time.time() - total_started
    passed = sum(1 for r in results if r[1] == "PASS")
    print("\n" + "=" * 68)
    print(f"结果：{passed} 通过 / {len(results) - passed} 失败，共 {len(results)} 套，耗时 {total:.1f}s")
    print("=" * 68)
    if not failed:
        print("全部通过 ✓")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
