"""P1 five-port, auth, proxy and read-only monitor probe (no secrets printed)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(r"C:\ProjectYeb\P1D")
PORTS = [12301, 12401, 12501, 12601, 12701]
WEB = "http://127.0.0.1:12301"
API = "http://127.0.0.1:12401"
MON = "http://127.0.0.1:12701"


def load_env() -> dict[str, str]:
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def req(url: str, method: str = "GET", data: dict | None = None, token: str = "") -> tuple[int, dict | str]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw[:80]
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception as exc:
        return -1, repr(exc)


def tcp_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return True
    except OSError:
        return False


def docker_exec(container: str, args: list[str], env: dict[str, str] | None = None) -> tuple[int, str]:
    cmd = ["docker", "exec"]
    for k, v in (env or {}).items():
        cmd += ["-e", f"{k}={v}"]
    cmd += [container] + args
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def main() -> int:
    env = load_env()
    results = {}
    results["tcp"] = {p: tcp_open(p) for p in PORTS}
    results["old_11111"] = tcp_open(11111)

    statuses = {}
    for path in ["/", "/SlimTrack.html", "/SlimTrack_files/app.js", "/SlimTrack_files/app.css", "/.env", "/docs/PORTS_AND_TRUST_DOMAIN.md"]:
        statuses[path] = req(WEB + path)[0]
    results["web"] = statuses

    results["api_health"] = req(API + "/health")[0]
    results["api_ready"] = req(API + "/ready")[0]
    results["api_no_auth_snapshot"] = req(API + "/api/v2/snapshot")[0]
    results["web_proxy_no_auth_snapshot"] = req(WEB + "/api/v2/snapshot")[0]
    login_status, login = req(API + "/api/v2/auth/login", "POST", {"username": "admin", "password": "AdminDemo@2026"})
    token = login.get("access_token", "") if isinstance(login, dict) else ""
    results["login"] = login_status
    results["api_auth_snapshot"] = req(API + "/api/v2/snapshot", token=token)[0]
    results["web_proxy_auth_snapshot"] = req(WEB + "/api/v2/snapshot", token=token)[0]

    results["monitor"] = {
        "health": req(MON + "/health")[0],
        "ready": req(MON + "/ready")[0],
        "metrics": req(MON + "/metrics")[0],
        "post_health": req(MON + "/health", "POST", {})[0],
        "admin_path": req(MON + "/api/v2/admin/health")[0],
    }

    redis_pw = env.get("REDIS_PASSWORD", "")
    pg_pw = env.get("POSTGRES_PASSWORD", "")
    app_pw = env.get("APP_DB_PASSWORD", "")
    redis_noauth = docker_exec("slimtrack-redis", ["redis-cli", "ping"])
    redis_auth = docker_exec("slimtrack-redis", ["redis-cli", "-a", redis_pw, "ping"])
    pg_admin = docker_exec("slimtrack-pg", ["psql", "-U", "slimtrack", "-d", "slimtrack", "-tAc", "select 1"], {"PGPASSWORD": pg_pw})
    pg_app = docker_exec("slimtrack-pg", ["psql", "-U", "slimtrack_app", "-d", "slimtrack", "-tAc", "select 1"], {"PGPASSWORD": app_pw})
    results["redis"] = {"noauth_rc": redis_noauth[0], "noauth_is_rejected": "NOAUTH" in redis_noauth[1], "auth_rc": redis_auth[0], "auth_pong": "PONG" in redis_auth[1]}
    results["postgres"] = {"admin_rc": pg_admin[0], "admin_ok": pg_admin[1].strip() == "1", "app_rc": pg_app[0], "app_ok": pg_app[1].strip() == "1"}

    ps = subprocess.run(["docker", "compose", "ps", "--format", "json"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
    try:
        rows = json.loads(ps.stdout) if ps.stdout.strip() else []
        results["containers"] = {r["Name"]: r["State"] for r in rows}
    except Exception:
        results["containers"] = ps.stdout[:200]

    print(json.dumps(results, ensure_ascii=False, indent=2))
    checks = {
        "five_ports": all(results["tcp"].values()),
        "old_port_closed": not results["old_11111"],
        "web_200": statuses.get("/") == 200 and statuses.get("/SlimTrack.html") == 200,
        "env_not_served": statuses.get("/.env") in (403, 404),
        "api_health": results["api_health"] == 200 and results["api_ready"] == 200,
        "api_auth": results["api_no_auth_snapshot"] == 401 and results["api_auth_snapshot"] == 200,
        "web_proxy": results["web_proxy_no_auth_snapshot"] == 401 and results["web_proxy_auth_snapshot"] == 200,
        "monitor_readonly": results["monitor"]["health"] == 200 and results["monitor"]["post_health"] in (403, 405),
        "redis_auth": results["redis"]["noauth_is_rejected"] and results["redis"]["auth_pong"],
        "pg_auth": results["postgres"]["admin_ok"] and results["postgres"]["app_ok"],
    }
    print("CHECKS", checks)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
