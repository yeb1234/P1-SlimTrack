# 可观测性 / 健康检查 / 日志治理线验收证据（2026-11-16）

> **历史口径说明**：本文是 2026-11-16 的历史验收记录，文中业务端口（宿主 `11111`、容器内 `8001`）、临时容器 `8003`、旧容器 `8000` 与当时实测结果均为旧时代原貌，保留不改，请勿照此操作。现行拓扑为 web `12301` / API `12401` / PG `12501` / Redis `12601` / 探针 `12701`，详见 [../PORTS_AND_TRUST_DOMAIN.md](../../engineering/PORTS_AND_TRUST_DOMAIN.md)。

分线：可观测性专线。范围 `Dockerfile`、`docker-compose.yml`、`backend/logging_setup.py`、`backend/request_log.py`、`backend/agent.py`、`backend/mcp_server/**`、`slimtrack_mcp.py`、新增 `tests/test_mcp_tool_logging.py`。
不触碰：测试隔离 compose/既有测试文件、`run_tests.py`、注册档案逻辑（`api_v2.py`、`storage/defaults.py`）、文档正文；业务 pg / redis 容器未重建未重启；8000 旧容器与其他项目容器未动。

- 仓库根：`C:\ProjectYeb\P1D`
- 分支 / HEAD：`feature/mcp-slimtrack-1.2` / `8b00903`
- 执行位置：Windows 宿主机；后端依赖只在容器内可用，脚本与测试一律在容器 `slimtrack-mcp` 内执行。
- 全程未执行任何 git 写操作（无 add / commit / stash / checkout）。

## 1. MCP 工具调用日志（`mcp_tool=`）

### 1.1 实现方式与覆盖口径

- 依赖钉版 `mcp==1.27.2`（`backend/requirements.txt`）。进容器核查：FastMCP 没有工具调用级 middleware 注册钩子；包内 `middleware` 字样仅指 Starlette HTTP/鉴权中间件。
- 唯一协议入口是 `ToolManager.call_tool`：`FastMCP.call_tool` → `manager.call_tool`。在该入口挂统一 async 包装器，28 个已注册工具（含后续新增）全部经此入口，零遗漏，不需要逐个改工具函数源码，也不存在「新加工具忘了挂装饰器」的缺口。
- 包装器幂等：二次调用只返回当前工具数，不重复包装。
- 每行字段：`name=` 工具名、`status=` `ok|error`、`duration_ms=` 墙钟耗时、`user_id=` 租户（入参 `user_id` → `SLIMTRACK_USER_ID` 环境默认 → `unknown`）、`arg_summary=` 脱敏入参摘要；失败行带 `error=` 异常类型。
- 入参脱敏：密钥类键名（password/token/secret/api_key/authorization/...）值打 `***`；dict/list 递归脱敏；单值截断 80 字符，整段摘要截断 300 字符；密钥原文不进日志。
- 异常路径：先 `logger.exception` 打全堆栈，再补一条结构化 `error` 行，异常原样上抛，不吞错。

### 1.2 28 工具覆盖证据

工具注册计数（源码装饰器 `@mcp.tool` 实测）：

| 模块 | 工具数 |
|---|---|
| `tools_read.py` | 19 |
| `tools_write.py` | 6 |
| `tools_ai.py` | 3 |
| 合计 | **28** |

容器内导入 `backend.mcp_server` 实测：

```
TOOL_COUNT= 28
```

测试断言（`tests/test_mcp_tool_logging.py`，容器内运行）：

```
PASS registered tool count == 28
PASS ToolManager entry is instrumented
PASS tools listed without duplicates
```

入口包装标记：`manager._slimtrack_logging = True`。

### 1.3 真实 `mcp_tool=` 日志原文（`logs/app.log`）

stdio 探针调用 `get_profile`（`user_id=stdio_probe`）落盘行：

```
2026-11-16 20:05:13+08:00 INFO    [-] mcp_tool= name=get_profile status=ok duration_ms=70.7 user_id=stdio_probe args=user_id=stdio_probe  status=ok duration_ms=70.7 tool=get_profile user_id=stdio_probe arg_summary=user_id=stdio_probe
```

同批另外两条只读工具（在进程内探针中触发）：

```
2026-11-16 20:04:51+08:00 INFO    [-] mcp_tool= name=lookup_food status=ok duration_ms=9.5 user_id=unknown args=query=鸡胸肉  status=ok duration_ms=9.5 tool=lookup_food user_id=unknown arg_summary=query=鸡胸肉
2026-11-16 20:04:51+08:00 INFO    [-] mcp_tool= name=get_weight_recommendation status=ok duration_ms=42.7 user_id=unknown args=height=176 weight=78.6 age=34  status=ok duration_ms=42.7 tool=get_weight_recommendation user_id=unknown arg_summary=height=176 weight=78.6 age=34
```

## 2. LLM 调用日志（`llm_call=`）

### 2.1 实现口径

- 每次 `invoke`（含空回复后的大预算重试）各发一行 `llm_call=`；成功与失败都记。
- 字段：`model`、`user_id`、`duration_ms`、`prompt_tokens`、`completion_tokens`、`status=ok|error`；失败行带 `error=` 异常类型。
- usage 取自 `AIMessage.usage_metadata`（`input_tokens/output_tokens`），回退 `response_metadata.usage`；provider 未上报则记 `unknown`，不编造 0 或估算值。
- `httpx`、`httpcore` 日志级别压到 WARNING：原始 `HTTP Request: POST ... 200 OK` INFO 行不再冒充调用记录；失败时的异常堆栈保留。

### 2.2 成功行原文（真实 `/chat`，2026-11-16 20:06:00）

```
2026-11-16 20:06:00+08:00 INFO    [5572b6e82188] llm_call= status=ok model=deepseek-v4.1-flash-1017 user_id=loggrep_test duration_ms=2494.8 prompt_tokens=2511 completion_tokens=96  status=ok duration_ms=2494.8 user_id=loggrep_test model=deepseek-v4.1-flash-1017 prompt_tokens=2511 completion_tokens=96
```

### 2.3 失败行原文（渠道限流 429，2026-11-16 19:55:28）

```
2026-11-16 19:55:28+08:00 ERROR   [4bd679a6e748] llm_call= status=error model=deepseek-v4.1-flash-1017 user_id=loggrep_test duration_ms=1799.9 prompt_tokens=unknown completion_tokens=unknown error=RateLimitError  status=error duration_ms=1799.9 user_id=loggrep_test error=RateLimitError model=deepseek-v4.1-flash-1017 prompt_tokens=unknown completion_tokens=unknown
```

伴随外层异常堆栈（`logger.exception`，节选自 `logs/app.log`）：

```
2026-11-16 19:55:28+08:00 ERROR   [4bd679a6e748] LLM invoke failed for user=loggrep_test: RateLimitError
Traceback (most recent call last):
  File "/app/backend/agent.py", line 388, in chat
    response = self._invoke_llm(llm, messages)
  File "/app/backend/agent.py", line 331, in _invoke_llm
    response = llm.invoke(messages)
  ...
openai.RateLimitError: Error code: 429 - {'error': {'message': 'Channel rate limit reached for model', ...}}
```

### 2.4 附带修复：Alembic 迁移 clobber 应用日志配置

验收中发现一条隐藏缺陷（影响本线 LLM/异常落盘）：首次访问 DB 时，进程内 Alembic 迁移走 `backend/migrations/env.py` 的 `fileConfig`，其默认 `disable_existing_loggers=True` 会把应用已有 logger 全部禁用，并把 root 压到 WARN。表现为：构造 agent 后 `slimtrack.agent.disabled=True`、有效级别 30，`llm_call=` 行与 `logger.exception` 堆栈全部静默丢弃。

修复（见第 9 节越界改动说明）：

- `env.py`：`fileConfig(..., disable_existing_loggers=False)`。
- `migrations.py`：迁移成功后重放 `setup_logging()`，恢复应用 handler 与级别。

修复后容器内实测：

```
root.level= 20 agent.disabled= False eff= 20 info_enabled= True
```

## 3. 多 worker 进程安全的文件轮转

### 3.1 实现

`backend/logging_setup.py` 的 `ProcessSafeRotatingFileHandler`：

- `fcntl.flock` 独占锁，锁文件为 `<logfile>.lock`；`shouldRollover` + `do_rollover` + 写盘整个临界区持锁，finally 释放。
- 轮转规格保持 `maxBytes=10MB`、`backupCount=3`；`LOG_FILE` 环境变量行为不变。
- 写文件失败只向 stderr 打印，不阻塞启动；无 `fcntl` 平台（Windows 开发机）退化为普通 handler。
- 零新增第三方依赖，镜像离线可复现。

### 3.2 并发验证（最终构建上复跑）

临时容器 `slimtrack-mp-check`：宿主 `8003:8001`，`WEB_CONCURRENCY=3`，`LOG_FILE=/app/logs/check.log`，挂 compose 业务网络。容器日志确认 3 个 worker 进程：

```
INFO:     Started server process [8]
INFO:     Started server process [9]
INFO:     Started server process [10]
```

施压：32 线程池并发 `GET /api/v1/users/demo_glp1/snapshot`，**N=220**。

| 指标 | 计数 |
|---|---|
| HTTP 200 | 220 / 220（耗时 1.9s） |
| `check.log` 请求行 | 220 |
| 唯一 request_id | 220 |
| 状态分布 | 全 200 |
| 截断 / 交错行 | 0 |
| 缺字段行（无 `duration_ms=` / `user=`） | 0 |
| 重复 request_id | 0 |
| 堆栈续行 | 0 |

校验口径：每行必须以带偏移的时间戳开头；非时间戳开头且非 Traceback 续行即判为破损行；request_id 去重比对。验证结束后临时容器与临时日志目录已删除。

## 4. 请求日志：user 标识与时区

### 4.1 实现

- `backend/request_log.py`：从 `Authorization: Bearer <JWT>` 第二段 base64url 解出 `sub` 写入 `user=` 字段；**不验签**，仅用于日志定位，路由自身鉴权独立完成。无 Bearer / 格式错误 / 无 `sub` 记 `user=-`；原始 token 绝不写日志。
- 时区：`backend/logging_setup.py` 默认业务时区 UTC+8，`TZ_OFFSET` 环境变量可覆盖（如 `TZ_OFFSET=+09:00`）；非法值回退 UTC+8，不拖垮日志。
- 文本格式时间戳：`YYYY-MM-DD HH:MM:SS+08:00`；JSON 格式 `ts` 为 ISO8601 带毫秒与偏移。

### 4.2 日志样例原文（`logs/app.log`，2026-11-16 20:06:43）

无 token 请求（`user=-`）：

```
2026-11-16 20:06:43+08:00 INFO    [338e274bc952] GET /api/v1/users/demo_glp1/snapshot -> 200 (5.8ms) ip=172.23.0.1  method=GET path=/api/v1/users/demo_glp1/snapshot status=200 duration_ms=5.8 user=-
```

伪造 Bearer（未验签，仅解析 `sub=loggrop_test`；端点 401 由鉴权层独立拒绝）：

```
2026-11-16 20:06:43+08:00 WARNING [0cd1293890fc] GET /api/v2/events -> 401 (2.0ms) ip=172.23.0.1  method=GET path=/api/v2/events status=401 duration_ms=2.0 user=loggrop_test
```

## 5. 应用容器健康检查

`Dockerfile` 镜像基础 `python:3.11-slim`，无 curl/wget；HEALTHCHECK 用标准库 urllib 打无依赖的 `/health`：

```
HEALTHCHECK --interval=15s --timeout=3s --start-period=15s --retries=5 \
  CMD python -c "import urllib.request,sys; r=urllib.request.urlopen('http://127.0.0.1:8001/health',timeout=2); sys.exit(0 if r.status==200 else 1)"
```

`docker ps` 实测（compose 项目名固定为 `p1d`，容器名固定为 `slimtrack-mcp`）：

```
slimtrack-mcp | Up 2 minutes (healthy) | 0.0.0.0:8001->8001/tcp, [::]:8001->8001/tcp
```

`docker inspect slimtrack-mcp`：

```
Health.Status=healthy FailingStreak=0
Healthcheck.Test=CMD-SHELL python -c "import urllib.request,sys; r=urllib.request.urlopen('http://127.0.0.1:8001/health',timeout=2); sys.exit(0 if r.status==200 else 1)"
Interval=15000000000 Timeout=3000000000 StartPeriod=15000000000 Retries=5
```

（纳秒值：间隔 15s、超时 3s、宽限期 15s、重试 5 次。）

## 6. Compose 日志驱动轮转

`docker-compose.yml` 的 `slimtrack-mcp` 服务新增 `logging` 段，口径与 `docs/LOGGING.md` 的「json-file 10MB × 3」一致（未改文档正文）：

```yaml
logging:
  driver: json-file
  options:
    max-size: "10m"
    max-file: "3"
```

`docker inspect slimtrack-mcp` 的 `HostConfig.LogConfig`：

```
LogDriver=json-file Config={"max-file":"3","max-size":"10m"}
```

## 7. stdio 模式日志路由（硬指标：stdout 纯净）

### 7.1 实现口径

- MCP 独立进程（`python -m backend.mcp_server` / `python slimtrack_mcp.py`）装配走 `setup_mcp_logging()`：handler 全部指向 `sys.stderr`，可选再挂 `LOG_FILE` 文件 handler；**没有任何 handler 写 stdout**。
- 即用即生效：包导入时 `install_tool_logging` 即装配，入口脚本在 `mcp.run` 前再次确保；不依赖 uvicorn 启动钩子。
- FastMCP 构造时自行 `logging.basicConfig` 抢装配；`setup_logging` 打 `_slimtrack_configured` 标记，独立 MCP 进程检测到未配置过就替换 basicConfig 噪声；HTTP/uvicorn 进程已有标记则跳过，既有 stdout 行为不变。
- JSON-RPC 协议帧只走 stdout；日志行走 stderr，不会打断协议流。

### 7.2 真实 stdio 调用取证

客户端依次发 `initialize`（id=1）、`notifications/initialized`、`tools/call get_profile`（id=2，`user_id=stdio_probe`），stdout / stderr 分别捕获。

**stdout（2 帧，逐行 `json.loads` 通过，均为 `jsonrpc:"2.0"`，无任何日志文本）：**

```
{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05","capabilities":{"experimental":{},"prompts":{"listChanged":false},"resources":{"subscribe":false,"listChanged":false},"tools":{"listChanged":false}},"serverInfo":{"name":"SlimTrack Health Assistant","version":"1.27.2"},"instructions":"..."}}
{"jsonrpc":"2.0","id":2,"result":{"content":[{"type":"text","text":"{ ... profile json ... }"}],"structuredContent":{...},"isError":false}}
```

**stderr（含一条 pydantic 警告的两行续行、一条 MCP 框架处理日志、一条工具日志；协议帧不在此）：**

```
/usr/local/lib/python3.11/site-packages/pydantic_settings/sources/utils.py:51: IncompleteFieldDefinitionWarning: ...
2026-11-16 20:05:13+08:00 INFO    [-] Processing request of type CallToolRequest
2026-11-16 20:05:13+08:00 INFO    [-] mcp_tool= name=get_profile status=ok duration_ms=70.7 user_id=stdio_probe args=user_id=stdio_probe  status=ok duration_ms=70.7 tool=get_profile user_id=stdio_probe arg_summary=user_id=stdio_probe
```

文件审计行同时落盘（`logs/app.log` 20:05:13，见 1.3 节）。测试断言：

```
PASS stdio initialize is JSON-RPC
PASS stdio tools/call is JSON-RPC
PASS stdout frame is JSON-RPC
PASS stdout frame is JSON-RPC
PASS stdout carries no log text
PASS stderr has an mcp_tool= line
PASS stderr mcp_tool carries name=
PASS stderr mcp_tool carries status=
PASS stderr mcp_tool carries duration_ms=
PASS stderr mcp_tool carries user_id=
PASS log file carries an mcp_tool= line
```

## 8. 测试文件与运行方式

新增 `tests/test_mcp_tool_logging.py`：

- 后端地址读 `SLIMTRACK_BASE_URL`（默认 `http://127.0.0.1:8001`）；日志路径读 `SLIMTRACK_LOG_FILE`（默认 `./logs/app.log`）。
- 覆盖：注册工具数 == 28、入口包装标记、3 个不同工具的 `mcp_tool=` 字段齐全、密钥不出现在摘要、`llm_call=` 记录格式（model/user_id/duration_ms/status/prompt_tokens/completion_tokens）、usage 缺失记 `unknown`、文件行形状、stdio stdout 逐行 JSON-RPC 且无日志文本、stderr 有 `mcp_tool=` 行且字段齐全、文件落盘。
- 实时 `/chat` 探针默认关闭，`SLIMTRACK_LLM_PROBE=1` 才启用（模型渠道有日配额/限流）。

容器内运行（宿主机 Python 3.13 缺后端依赖，无法直跑）：

```
docker exec -w /app slimtrack-mcp python tests/test_mcp_tool_logging.py
```

结果：`ALL MCP/LLM LOGGING CHECKS PASSED`，无 FAIL 项。

## 9. 改动文件清单（绝对路径）

本线新增/修改：

- `C:\ProjectYeb\P1D\Dockerfile` — HEALTHCHECK（urllib 打 `/health`，15s/3s/start-period 15s/retries 5）。
- `C:\ProjectYeb\P1D\docker-compose.yml` — `slimtrack-mcp` 的 `logging` 段（json-file，10m × 3）。
- `C:\ProjectYeb\P1D\backend\logging_setup.py` — 业务时区与偏移、字段白名单、进程安全轮转 handler、`httpx/httpcore` 降级、`setup_logging(console=...)` stderr 分支、`setup_mcp_logging()` 与 `_slimtrack_configured` 标记。
- `C:\ProjectYeb\P1D\backend\request_log.py` — Bearer `sub` 轻解析写入 `user=`，token 不落日志。
- `C:\ProjectYeb\P1D\backend\agent.py` — `_extract_usage`、`_invoke_llm`（ok/error 各一行 `llm_call=`），`chat()` 两处 invoke 改造。
- `C:\ProjectYeb\P1D\backend\mcp_server\__init__.py` — 导入后调用 `install_tool_logging`，导出 `TOOL_COUNT`。
- `C:\ProjectYeb\P1D\backend\mcp_server\tool_logging.py` — 新增，ToolManager 入口统一包装器与脱敏摘要。
- `C:\ProjectYeb\P1D\backend\mcp_server\__main__.py` — stdio 入口前调用 `setup_mcp_logging()`。
- `C:\ProjectYeb\P1D\slimtrack_mcp.py` — 独立入口前调用 `setup_mcp_logging()`。
- `C:\ProjectYeb\P1D\tests\test_mcp_tool_logging.py` — 新增测试文件。

**越出初版文件清单、但为修复日志 clobber 所必需的两处**（请验收环节复核）：

- `C:\ProjectYeb\P1D\backend\migrations\env.py` — `fileConfig(..., disable_existing_loggers=False)`。
- `C:\ProjectYeb\P1D\backend\migrations.py` — 迁移成功后重放 `setup_logging()` 恢复应用日志配置。

未触碰：`backend/api_v2.py`、`backend/storage/defaults.py`、`run_tests.py`、`tests/` 下既有测试、`docker-compose.test.yml`、播种/清理脚本、`docs/LOGGING.md` 正文。

## 10. 需验收环节复核的点

1. **Alembic 两处改动在本线初版清单之外**：根因是进程内迁移的 `fileConfig` 禁用了应用 logger；改动仅日志行为，未动迁移逻辑与 SQL。请确认可接受。
2. **模型渠道间歇 429 限流**：`error` 路径已取证（RateLimitError 行 + 堆栈）；`ok` 行取自 20:06:00 一次真实成功 `/chat`。若验收时渠道仍限流，`ok` 行可待限流恢复后复跑 `/chat` 复核。
3. **历史日志残留**：`logs/app.log` 中重建前的旧行仍是 UTC 无时区格式、偶有旧 `HTTP Request` 行，属历史记录，不是新输出；轮转 10MB × 3 会逐步覆盖。
4. **JSON 格式日志**：容器当前 `LOG_FORMAT=text`；JSON `ts` 带偏移由 `JsonFormatter` 单测覆盖（测试内构造 record 校验字段），未在 text 部署下取到真实 JSON 行样例。
5. **stdio 进程的文件落盘**：仅当 `LOG_FILE` 配置时挂文件 handler；未配置时日志只进 stderr（协议流仍纯净）。
6. 并行 Agent 的测试栈容器（`slimtrack-test-*`）与业务库容器均未被本线 `down`/`rm`/重启；临时验证容器 `slimtrack-mp-check` 已删除。
