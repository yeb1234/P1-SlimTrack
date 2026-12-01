"""SlimTrack 后端配置。"""

import os


def _load_env_file(path: str) -> None:
    """把 .env 里的 KEY=VALUE 读进环境变量。

    已经存在的环境变量优先，这样 Docker Compose 可以通过 `environment:`
    注入覆盖值。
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


# 如果存在 backend/.env 就加载（该文件不入库）。config.py 现在位于
# backend/core/，所以要再往上走一层。
_load_env_file(os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"
))

# LLM API 配置：只从环境变量 / .env 读取，绝不硬编码。
# P1D 固定 DeepSeek 官方 Flash；不配置 Pro/其它模型，也不做模型降级。
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-flash")

# 服务端
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8001"))

# 阿里云百炼 WebSearch MCP。key 只从进程环境 / 本地 .env 读取，
# 绝不能进入前端或日志。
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

# Langfuse v4 可观测。SDK 是 v5，发送的是 OTel 事件，只兼容 v4 服务端。
# 两个 key 没有同时存在时 tracing 是 no-op，所以没装本地 Langfuse 的
# 克隆环境也能正常启动。
LANGFUSE_ENABLED = os.getenv("LANGFUSE_ENABLED", "true").lower() in ("1", "true", "yes")
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY", "")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY", "")
LANGFUSE_BASE_URL = os.getenv("LANGFUSE_BASE_URL", "http://127.0.0.1:12795")
LANGFUSE_ENVIRONMENT = os.getenv("LANGFUSE_ENVIRONMENT", "p1-local")
LANGFUSE_RELEASE = os.getenv("LANGFUSE_RELEASE", "")
LANGFUSE_SAMPLE_RATE = float(os.getenv("LANGFUSE_SAMPLE_RATE", "1.0"))
# 健康提示词包含档案数据。本地 demo 默认开启采集，但必须可关闭，
# 并且导出副本要截断。
LANGFUSE_CAPTURE_CONTENT = os.getenv(
    "LANGFUSE_CAPTURE_CONTENT", "true"
).lower() in ("1", "true", "yes")
LANGFUSE_MAX_TEXT_CHARS = int(os.getenv("LANGFUSE_MAX_TEXT_CHARS", "4000"))

# Agent 配置
MAX_TOKENS_DEFAULT = 300       # 短回复
MAX_TOKENS_DETAILED = 1500     # 详细回复
TEMPERATURE = 0.7
# /chat（v1）和 /api/v2/chat 共用同一轮聊天的长度限制。统一放在这里，
# 不要在两个路由里各硬编码一份。
CHAT_MESSAGE_MAX_CHARS = int(os.getenv("CHAT_MESSAGE_MAX_CHARS", "2000"))
CHAT_CONTEXT_MAX_CHARS = int(os.getenv("CHAT_CONTEXT_MAX_CHARS", "20000"))
HITL_PENDING_TTL_SECONDS = int(os.getenv("HITL_PENDING_TTL_SECONDS", "1800"))
LLM_REQUEST_TIMEOUT_SECONDS = float(os.getenv("LLM_REQUEST_TIMEOUT_SECONDS", "90"))
# OpenAI 兼容客户端会自己重试超时。一份报告已经占用 worker 最多 90 秒，
# 再藏两次重试就会占 270 秒。
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "0"))

# 报告生成并发。一份报告就是一次长 LLM 调用；没有全局上限时，一阵
# “生成报告”点击会耗尽供应商配额，并让所有租户一起等最慢的请求。
# 这些值是每进程的；多副本时每个副本各有一份额度。
REPORT_MAX_CONCURRENCY = int(os.getenv("REPORT_MAX_CONCURRENCY", "2"))
REPORT_QUEUE_MAX = int(os.getenv("REPORT_QUEUE_MAX", "32"))
REPORT_SYNC_WAIT_SECONDS = float(os.getenv("REPORT_SYNC_WAIT_SECONDS", "20"))
REPORT_JOB_TTL_SECONDS = int(os.getenv("REPORT_JOB_TTL_SECONDS", "600"))
REPORT_CACHE_TTL_SECONDS = int(os.getenv("REPORT_CACHE_TTL_SECONDS", "21600"))
# 供应商 TPM 限制由所有租户共享。429 在 worker 内部带抖动退避重试，
# 不能变成用户侧的永久 503。
REPORT_MAX_ATTEMPTS = int(os.getenv("REPORT_MAX_ATTEMPTS", "3"))
REPORT_RETRY_BASE_SECONDS = float(os.getenv("REPORT_RETRY_BASE_SECONDS", "6"))
REPORT_RETRY_MAX_SECONDS = float(os.getenv("REPORT_RETRY_MAX_SECONDS", "30"))

# DeepSeek 官方 API 的推理（思维链）控制。
# 默认关闭思考；关闭时 API 不应返回 reasoning_content。`none` 作为第二道保险。
ENABLE_THINKING = os.getenv("ENABLE_THINKING", "false").lower() in ("1", "true", "yes")
REASONING_EFFORT = os.getenv("REASONING_EFFORT", "none")  # 取值：none / low / high / max

# 认证：生产环境必须通过环境变量提供 JWT secret。
# 开发默认值只是为了让 demo 不用配置就能启动。
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-insecure-secret-change-me")
JWT_TTL_SECONDS = int(os.getenv("JWT_TTL_SECONDS", "86400"))
PBKDF2_ROUNDS = int(os.getenv("PBKDF2_ROUNDS", "200000"))

# v1 身份策略。`jwt` 是生产契约：所有账号级 v1 路由都校验 Bearer token，
# 忽略客户端传入的 user_id。`legacy` 只留给旧测试夹具，生产永远不要设置。
V1_AUTH_MODE = os.getenv("V1_AUTH_MODE", "jwt").strip().lower()
if V1_AUTH_MODE not in ("jwt", "legacy"):
    V1_AUTH_MODE = "jwt"

# 公开 demo 租户。浏览器拿到短期、demo scope 的 JWT，这样匿名体验也有
# 签名身份；它只能解析到这个租户，不能调 v2 账号管理接口。
DEMO_LOGIN_ENABLED = os.getenv("DEMO_LOGIN_ENABLED", "true").strip().lower() in ("1", "true", "yes")
DEMO_TENANT_ID = os.getenv("DEMO_TENANT_ID", "default").strip() or "default"
DEMO_TOKEN_TTL_SECONDS = int(os.getenv("DEMO_TOKEN_TTL_SECONDS", "43200"))

# 存储后端：postgres（默认）或 file（legacy，仅用于迁移）。
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "postgres").lower()
# 应用连接：最小权限角色，RLS 才真正生效（superuser 会绕过）。
DATABASE_URL = os.getenv(
    "DATABASE_URL", "postgresql://slimtrack_app:slimtrack_app_pw@localhost:5432/slimtrack"
)
# Owner 连接：只用于 DDL、角色初始化和一次性迁移。
DATABASE_ADMIN_URL = os.getenv(
    "DATABASE_ADMIN_URL", "postgresql://slimtrack:slimtrack@localhost:5432/slimtrack"
)
APP_DB_ROLE = os.getenv("APP_DB_ROLE", "slimtrack_app")
APP_DB_PASSWORD = os.getenv("APP_DB_PASSWORD", "slimtrack_app_pw")
# 连接池大小：Postgres 每个连接都会起一个进程，所以每个副本必须保持
# 很小。只有前面挂了 PgBouncer 才考虑调大。
DB_POOL_MIN = int(os.getenv("DB_POOL_MIN", "1"))
DB_POOL_MAX = int(os.getenv("DB_POOL_MAX", "10"))
DB_POOL_TIMEOUT = float(os.getenv("DB_POOL_TIMEOUT", "10"))

# L1 进程内缓存。L2（Redis）是可选的，见后面的 REDIS_URL。
CACHE_L1_MAXSIZE = int(os.getenv("CACHE_L1_MAXSIZE", "256"))
CACHE_L1_TTL = int(os.getenv("CACHE_L1_TTL", "120"))  # 秒
CACHE_SNAPSHOT_TTL = int(os.getenv("CACHE_SNAPSHOT_TTL", "60"))

# Redis：L2 缓存 + 分布式限流 + token 吊销。
# 可选；连不上时 API 降级为 L1 + 单机内存限流。
REDIS_ENABLED = os.getenv("REDIS_ENABLED", "true").lower() in ("1", "true", "yes")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# 限流。一个人开几个标签页时，每 IP 600/分钟是实际够用的上限
# （一次页面加载就会打 6-8 个 API）；/auth 单独用更低的额度，
# 因为那个端点面对的是撞库。
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "600"))
# 认证单独一套额度：30/分钟仍能挡住撞库，同时给测试套件或办公室 NAT
# 留出注册几个租户的空间。
AUTH_RATE_LIMIT_PER_MINUTE = int(os.getenv("AUTH_RATE_LIMIT_PER_MINUTE", "30"))

# 生产网关后面，每个 socket 对端都是网关自己。不开这个开关，限流会退化
# 成一个全局桶，审计日志也会把每个用户记成网关 IP。默认关闭：
# X-Forwarded-For 客户端可以伪造，只有确认代理会设置它时才可信。
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "false").lower() in ("1", "true", "yes")

# 管理 API（租户操作）。为空时路由返回 503；没有管理 token 的安装
# 不能暴露配额/清除端点。
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")

# CORS 白名单（逗号分隔）。不要把 "*" 和 credentials 一起用。
CORS_ALLOW_ORIGINS = [
    o.strip() for o in os.getenv(
        "CORS_ALLOW_ORIGINS",
        "http://localhost:12301,http://127.0.0.1:12301,"
        "http://localhost:12401,http://127.0.0.1:12401,"
        "http://localhost:8001,http://127.0.0.1:8001",
    ).split(",") if o.strip()
]
