"""结构化日志与请求上下文。

在此之前，`docker logs` 里只有启动行：没有请求日志，也没有 traceback。
排查一个 500 只能在本地复现，而且没法回答“谁调的、花了多久、哪一步失败”。

设计取舍：

- **一个请求一行**，JSON 可选。小规模安装不需要日志管道，只需要能
  `docker logs | grep <request-id>` 看到一次调用的完整故事。
- **request_id 放在 ContextVar**，不靠函数参数层层传递。处理请求期间
  打出的每一行日志都会自动带上它。
- **跳过探针端点。** /health、/ready 和 /metrics 每隔几秒就被监控打一次，
  记下来会把真正有用的日志淹没。
- **脱敏显式做，不做全自动。** 名字像密钥的字段会被替换；其他字段原样
  记录，因为一刀切脱敏经常会删掉你真正需要的信息。
"""

import json
import logging
from logging import handlers
import os
import re
import sys
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, MutableMapping

# RequestLogMiddleware 写入；请求外（启动、后台任务）为 "-"。
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

LOG_FORMAT = os.getenv("LOG_FORMAT", "text").lower()      # 格式：text / json
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()


def _parse_tz_offset(offset: str) -> timezone:
    """把 ISO 风格的时区偏移（`+08:00`、`-05:30`、`+0800`）解析成 tzinfo。

    解析失败时回退到 UTC+8（业务时区），坏的环境变量不能把日志系统搞挂。
    """
    match = re.match(r"^\s*([+-])(\d{2}):?(\d{2})\s*$", offset or "")
    if not match:
        return timezone(timedelta(hours=8))
    sign = 1 if match.group(1) == "+" else -1
    hours, minutes = int(match.group(2)), int(match.group(3))
    if hours > 23 or minutes > 59:
        return timezone(timedelta(hours=8))
    return timezone(timedelta(hours=sign * hours, minutes=sign * minutes))


# 业务时区：容器时钟是 UTC，但用户按 UTC+8 阅读日志。
# 可按部署覆盖，例如 TZ_OFFSET=+09:00。
BUSINESS_TZ = _parse_tz_offset(os.getenv("TZ_OFFSET", "+08:00"))

_SECRET_KEYS = {
    "password", "passwd", "secret", "token", "access_token", "refresh_token",
    "authorization", "api_key", "apikey", "jwt_secret", "salt", "password_hash",
}

# formatter 允许输出的额外字段。名单保持显式，
# 避免 LogRecord 里混入的键悄悄吞掉一整行。
_EXTRA_FIELDS = (
    "method", "path", "status", "duration_ms", "user", "ip",
    "action", "detail", "bytes",
    # MCP 工具调用行（mcp_tool=）
    "tool", "user_id", "arg_summary", "error",
    # LLM 调用行（llm_call=）
    "model", "prompt_tokens", "completion_tokens", "kind",
)


def redact(payload: dict) -> dict:
    """把键名看起来像凭据的值替换成掩码。"""
    out = {}
    for key, value in payload.items():
        if key.lower() in _SECRET_KEYS:
            out[key] = "***"
        elif isinstance(value, dict):
            out[key] = redact(value)
        else:
            out[key] = value
    return out


def _stamp(record: logging.LogRecord) -> str:
    """带明确时区偏移的本地时间，例如 `2026-11-16 18:52:05+08:00`。"""
    return datetime.fromtimestamp(record.created, BUSINESS_TZ).isoformat(
        timespec="seconds"
    ).replace("T", " ")


class TextFormatter(logging.Formatter):
    """人类可读格式，request id 固定放在行首。"""

    def format(self, record: logging.LogRecord) -> str:
        rid = getattr(record, "rid", None) or request_id_var.get()
        message = record.getMessage()
        base = f"{_stamp(record)} {record.levelname:<7} [{rid}] {message}"
        # 消息正文通常已经把字段写出来了（`ip=...`、
        # `mcp_tool= name=... status=ok duration_ms=...`）。再追加一遍
        # 会让同一行出现两次同名键，例如
        #   mcp_tool= ... duration_ms=40.1  ... duration_ms=40.1
        # 只追加消息里还没有的字段。前缀判断避免
        # `tool=` 命中 `mcp_tool=` 里面的子串。
        extras = {}
        for k in _EXTRA_FIELDS:
            value = getattr(record, k, None)
            if value is None:
                continue
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(k)}=", message):
                continue
            extras[k] = value
        if extras:
            base += "  " + " ".join(f"{k}={v}" for k, v in extras.items())
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


class JsonFormatter(logging.Formatter):
    """一行一个 JSON 对象，方便采集器读取。"""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, BUSINESS_TZ).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "rid": getattr(record, "rid", None) or request_id_var.get(),
        }
        for key in _EXTRA_FIELDS:
            value = getattr(record, key, None)
            if value is not None:
                entry[key] = value
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


# ---------- 进程安全的轮转文件 handler ----------

try:
    import fcntl  # 仅 POSIX；应用容器是 Linux。
    _HAS_FCNTL = True
except ImportError:  # 没有 POSIX 模块的 Windows 开发机。
    _HAS_FCNTL = False


class ProcessSafeRotatingFileHandler(handlers.RotatingFileHandler):
    """用独占锁把 emit 和轮转串行化的 RotatingFileHandler。

    标准库的 RotatingFileHandler 不是多进程安全的：WEB_CONCURRENCY>1 时
    多个 worker 会追加同一个文件。两个进程可能同时决定轮转，互相重命名/
    截断对方的归档，并发追加还会把一行日志从中间截断。这里在日志文件旁
    放一个锁文件，在整个 emit 临界区持有独占 flock，让轮转和写入按进程
    保持原子。

    不引入新的第三方依赖：fcntl 是 Linux 标准库。没有 fcntl 的平台锁是
    no-op，行为与标准 handler 一致。
    """

    def __init__(self, filename, *args, **kwargs):
        super().__init__(filename, *args, **kwargs)
        self._lock_path = f"{filename}.lock"
        self._lock_fd = None
        if _HAS_FCNTL:
            try:
                self._lock_fd = os.open(self._lock_path, os.O_CREAT | os.O_RDWR, 0o644)
            except OSError:
                # 锁文件创建失败也绝不能阻塞日志/启动。
                self._lock_fd = None

    def _acquire(self) -> None:
        if self._lock_fd is not None:
            fcntl.flock(self._lock_fd, fcntl.LOCK_EX)

    def _release(self) -> None:
        if self._lock_fd is not None:
            fcntl.flock(self._lock_fd, fcntl.LOCK_UN)

    def emit(self, record: logging.LogRecord) -> None:
        self._acquire()
        try:
            # shouldRollover + do_rollover + 实际写入都在
            # 这段加锁区内完成。
            super().emit(record)
        finally:
            self._release()

    def close(self) -> None:
        super().close()
        if self._lock_fd is not None:
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = None


def setup_logging(console: str = "stdout") -> None:
    """在 uvicorn 完成自己的配置后，统一配置一次 root logger。

    `console="stdout"` 保持 HTTP/uvicorn 的行为（docker logs 走 stdout）。
    `console="stderr"` 给独立 MCP stdio 进程用：JSON-RPC 协议流占用 stdout，
    日志 handler 不能往那里写。
    """
    formatter = JsonFormatter() if LOG_FORMAT == "json" else TextFormatter()
    handlers: list[logging.Handler] = []

    # 控制台：`docker logs` 看到的内容。直接写原始 fd，因为 uvicorn
    # 的进程处理可能把 sys.stdout 包一层，绑定到 wrapper 的 handler
    # 会吞掉日志。
    stream = sys.stderr if console == "stderr" else (sys.__stdout__ or sys.stdout)
    console = logging.StreamHandler(stream)
    console.setFormatter(formatter)
    handlers.append(console)

    # 文件：更可靠的路径。容器里请求 handler 的控制台输出
    # 曾经到不了 `docker logs`，即使启动行能到，所以应用日志
    # 也写一份到挂载卷上的轮转文件。
    log_file = os.getenv("LOG_FILE", "").strip()
    if log_file:
        try:
            os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
            file_handler = ProcessSafeRotatingFileHandler(
                log_file, maxBytes=10 * 1024 * 1024, backupCount=3, encoding="utf-8"
            )
            file_handler.setFormatter(formatter)
            handlers.append(file_handler)
        except Exception as exc:      # 日志失败绝不能阻塞启动
            print(f"[logging] file handler unavailable: {exc}", file=sys.stderr)

    root = logging.getLogger()
    # 替换而不是追加：否则 uvicorn 默认 handler 会把同一条记录
    # 用两种格式打印两遍。
    root.handlers = handlers
    root.setLevel(LOG_LEVEL)
    # 标记位：让后续独立 MCP 的 setup 调用能区分“HTTP 应用进程
    # 已经接管日志”和 FastMCP 的 basicConfig 噪音。
    root._slimtrack_configured = True

    # uvicorn 用 dictConfig(disable_existing_loggers=True) 配置日志，
    # 会禁用所有在 import 时已存在的 logger——包括我们自己的
    # 模块级 logger。它们会一直 disabled 并静默丢记录
    # （已验证：请求处理中 slimtrack.request.disabled == True）。
    for name in list(logging.root.manager.loggerDict):
        if name == "uvicorn.access":
            continue
        logging.getLogger(name).disabled = False
    # 请求日志已经带 request id 和耗时；uvicorn 的 access 行
    # 只是同一事件的第二份、更差的副本。
    logging.getLogger("uvicorn.access").disabled = True

    # uvicorn 自己的 logger 保留 handler，但不能重复打印。
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True

    # SQLAlchemy 在 INFO 级别话很多，在这里又没什么有用信息。
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

    # httpx/httpcore 每次出站调用都会打一条原始
    # "HTTP Request: POST ... 200 OK" INFO 行。它们不是 LLM/工具审计记录；
    # 保留失败（WARNING+），压掉嘈杂的请求行，这样 grep 到的
    # 才是结构化的 llm_call= / mcp_tool= 条目。
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def setup_mcp_logging() -> None:
    """独立 MCP（stdio）进程的日志配置。

    协议帧走 stdout，所以这里的 handler 全部指向 stderr（再加上 LOG_FILE
    指定的可选轮转文件）。FastMCP 构造时会自己跑 `logging.basicConfig`；
    如果当前只有它挂的 handler，就替换掉，而不是继承它的 handler/级别。
    如果 FastAPI/HTTP 应用已经接管日志（嵌入式场景），保持原配置不动。
    """
    root = logging.getLogger()
    if getattr(root, "_slimtrack_configured", False):
        return
    setup_logging(console="stderr")


def ensure_logging() -> None:
    """日志配置被重置后做一次修复。

    uvicorn 可能在应用配置 *之后* 再应用自己的 dictConfig，既回退 root
    级别，又禁用已有 logger。每个请求检查一次只花几次属性读取，能扛住
    这种顺序问题。
    """
    root = logging.getLogger()
    access = logging.getLogger("uvicorn.access")
    if (root.level == logging.getLevelName(LOG_LEVEL)
            and not logging.getLogger("slimtrack.request").disabled
            and access.disabled):
        return
    setup_logging()


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
