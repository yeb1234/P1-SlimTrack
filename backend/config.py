"""SlimTrack Backend Configuration."""

import os


def _load_env_file(path: str) -> None:
    """Load KEY=VALUE lines from a .env file into the environment.

    Environment variables that are already set take precedence, which lets
    Docker Compose inject values via its `environment:` block.
    """
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


# Load backend/.env if present (kept out of git).
_load_env_file(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

# LLM API Configuration — supplied via environment / .env, never hardcoded.
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://token.sensenova.cn/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-v4-flash")

# Server
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8001"))

# Alibaba Cloud Bailian WebSearch MCP. The key is read from the process
# environment / local .env only; it must never reach the frontend or logs.
BAILIAN_MCP_API_KEY = os.getenv("BAILIAN_MCP_API_KEY", "")
BAILIAN_MCP_SEARCH_URL = os.getenv(
    "BAILIAN_MCP_SEARCH_URL",
    "https://dashscope.aliyuncs.com/api/v1/mcps/WebSearch/mcp",
)
BAILIAN_MCP_SEARCH_TOOL = os.getenv("BAILIAN_MCP_SEARCH_TOOL", "bailian_web_search")
BAILIAN_MCP_SEARCH_COUNT = max(1, min(10, int(os.getenv("BAILIAN_MCP_SEARCH_COUNT", "5"))))
BAILIAN_MCP_SEARCH_TIMEOUT_SECONDS = float(
    os.getenv("BAILIAN_MCP_SEARCH_TIMEOUT_SECONDS", "15")
)
BAILIAN_MCP_SEARCH_CACHE_TTL = int(os.getenv("BAILIAN_MCP_SEARCH_CACHE_TTL", "600"))

# Agent
MAX_TOKENS_DEFAULT = 300       # short reply
MAX_TOKENS_DETAILED = 1500     # detailed reply
TEMPERATURE = 0.7
LLM_REQUEST_TIMEOUT_SECONDS = float(os.getenv("LLM_REQUEST_TIMEOUT_SECONDS", "90"))
# OpenAI-compatible clients retry timeouts by themselves. One report already
# occupies a worker for up to 90s; two hidden retries would occupy it for 270s.
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "0"))

# Report generation concurrency. One report is a long LLM call; without a
# global ceiling a burst of "生成报告" clicks exhausts the provider quota and
# makes every tenant wait on the slowest request. These values are per
# process; with multiple replicas each replica gets its own share.
REPORT_MAX_CONCURRENCY = int(os.getenv("REPORT_MAX_CONCURRENCY", "2"))
REPORT_QUEUE_MAX = int(os.getenv("REPORT_QUEUE_MAX", "32"))
REPORT_SYNC_WAIT_SECONDS = float(os.getenv("REPORT_SYNC_WAIT_SECONDS", "20"))
REPORT_JOB_TTL_SECONDS = int(os.getenv("REPORT_JOB_TTL_SECONDS", "600"))
REPORT_CACHE_TTL_SECONDS = int(os.getenv("REPORT_CACHE_TTL_SECONDS", "21600"))
# Provider TPM limits are shared by every tenant. A 429 is retried with jittered
# backoff inside the worker; it must not turn into a permanent 503 for the user.
REPORT_MAX_ATTEMPTS = int(os.getenv("REPORT_MAX_ATTEMPTS", "3"))
REPORT_RETRY_BASE_SECONDS = float(os.getenv("REPORT_RETRY_BASE_SECONDS", "6"))
REPORT_RETRY_MAX_SECONDS = float(os.getenv("REPORT_RETRY_MAX_SECONDS", "30"))

# Reasoning (chain-of-thought) control for reasoning models.
# deepseek-v4.1-flash is a reasoning model; thinking can be disabled via
# extra_body={"chat_template_kwargs": {"thinking": False}}.
ENABLE_THINKING = os.getenv("ENABLE_THINKING", "false").lower() in ("1", "true", "yes")
REASONING_EFFORT = os.getenv("REASONING_EFFORT", "low")  # low / medium / high

# Auth — JWT secret MUST be provided via env in production.
# The dev default is only here so the demo boots without setup.
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-insecure-secret-change-me")
JWT_TTL_SECONDS = int(os.getenv("JWT_TTL_SECONDS", "86400"))
PBKDF2_ROUNDS = int(os.getenv("PBKDF2_ROUNDS", "200000"))

# Storage backend: postgres (default) or file (legacy, kept only for migration).
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "postgres").lower()
# App connection: least-privilege role, so RLS actually applies (superusers bypass it).
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://slimtrack_app:slimtrack_app_pw@localhost:5432/slimtrack"
)
# Owner connection: DDL, role bootstrap and one-off migrations only.
DATABASE_ADMIN_URL = os.getenv(
    "DATABASE_ADMIN_URL", "postgresql://slimtrack:slimtrack@localhost:5432/slimtrack"
)
APP_DB_ROLE = os.getenv("APP_DB_ROLE", "slimtrack_app")
APP_DB_PASSWORD = os.getenv("APP_DB_PASSWORD", "slimtrack_app_pw")
# Pool sizing: Postgres spawns a process per connection, so this must stay
# small per replica. Raise it only with PgBouncer in front.
DB_POOL_MIN = int(os.getenv("DB_POOL_MIN", "1"))
DB_POOL_MAX = int(os.getenv("DB_POOL_MAX", "10"))
DB_POOL_TIMEOUT = float(os.getenv("DB_POOL_TIMEOUT", "10"))

# L1 in-process cache. L2 (Redis) is optional — see REDIS_URL in a later iteration.
CACHE_L1_MAXSIZE = int(os.getenv("CACHE_L1_MAXSIZE", "256"))
CACHE_L1_TTL = int(os.getenv("CACHE_L1_TTL", "120"))  # seconds
CACHE_SNAPSHOT_TTL = int(os.getenv("CACHE_SNAPSHOT_TTL", "60"))

# Redis: L2 cache + distributed rate limiting + token revocation.
# Optional — if unreachable the API degrades to L1 + in-memory limits.
REDIS_ENABLED = os.getenv("REDIS_ENABLED", "true").lower() in ("1", "true", "yes")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Rate limiting. 600/min per IP is the practical ceiling for one person with a
# couple of tabs open (a page load alone fires 6-8 API calls); /auth keeps its
# own much lower budget because that endpoint is about credential stuffing.
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "600"))
# Auth is a separate budget: 30/min still stops credential stuffing, while
# leaving room for a test suite or an office NAT to register a few tenants.
AUTH_RATE_LIMIT_PER_MINUTE = int(os.getenv("AUTH_RATE_LIMIT_PER_MINUTE", "30"))

# LLM-heavy routes (/chat, /ai-health-report, /exercise-advice, /report) get
# their own, much smaller bucket. On a 2 GB host one in-flight chat call pins a
# worker for up to 90s; the global 600/min would let one client queue hundreds
# of them and swap the box to death. 8/min is roughly "a few questions, then
# wait" for a single human.
LLM_RATE_LIMIT_PER_MINUTE = int(os.getenv("LLM_RATE_LIMIT_PER_MINUTE", "8"))
# Hard ceiling on simultaneously running LLM calls across all callers. Requests
# past this are rejected immediately (503) rather than queued: a queue on a
# small box just moves the OOM later.
LLM_MAX_CONCURRENCY = int(os.getenv("LLM_MAX_CONCURRENCY", "2"))
# Daily token budget per tenant (prompt + completion combined). 60k/day covers
# a few dozen detailed reports; the point is to stop a loop from draining a
# paid key overnight, not to meter normal use.
LLM_TOKENS_PER_DAY = int(os.getenv("LLM_TOKENS_PER_DAY", "60000"))
# Inbound message is truncated to this many characters before it reaches the
# model. Prompt tokens, not completion tokens, are what blow up first: the
# system prompt already carries the whole profile snapshot.
LLM_MAX_PROMPT_CHARS = int(os.getenv("LLM_MAX_PROMPT_CHARS", "4000"))

# Behind the production gateway every socket peer is the gateway itself. Without
# this, rate limiting collapses into one global bucket and audit logs record the
# gateway's IP for every user. Off by default: X-Forwarded-For is client
# controllable, so it must only be trusted when a proxy actually sets it.
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "false").lower() in ("1", "true", "yes")

# Admin API (tenant operations). Empty means the routes return 503 — an
# install without an admin token must not expose quota/erase endpoints.
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")

# CORS allowlist (comma-separated). Never use "*" together with credentials.
CORS_ALLOW_ORIGINS = [
    o.strip() for o in os.getenv(
        "CORS_ALLOW_ORIGINS",
        "http://localhost:12301,http://127.0.0.1:12301,"
        "http://localhost:12401,http://127.0.0.1:12401,"
        "http://localhost:8001,http://127.0.0.1:8001",
    ).split(",") if o.strip()
]

# 看板状态同步接口（/api/kanban）的静态 key。留空表示禁用（接口返回 503），
# 免得任何一次部署都默认把写接口暴露出去。
KANBAN_KEY = os.getenv("KANBAN_KEY", "")
