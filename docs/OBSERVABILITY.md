# Langfuse v4 可观测

SlimTrack 把一次用户请求拆成两类 trace：请求级 span 包住整轮交互，LLM 调用作为 generation 子节点。Langfuse 只做旁路观测，**不可用时业务必须不受影响**。

## 接了什么

| Trace / observation | 类型 | 关键属性 |
|---|---|---|
| `chat.turn` | span（根） | `user_id`、`session_id`、`tags=[app:slimtrack, route:chat]`、`environment=p1-local`、消息摘要、是否降级 |
| `llm.chat` | generation | 模型、温度 / max_tokens / thinking、输入消息、回复、`input/output/total` token、错误级别 |
| `tool.web_search` | span | 查询词、来源数量、前 5 条标题；失败时记录异常 |
| `report.generate` | span（根，worker 线程） | `report_id`、排队时长、detailed、最终状态 / 错误码 |
| `llm.report` | generation | 报告 prompt 摘要、回复、token、429 / 超时 / 空回复状态 |

一次 `/chat` 的典型树：

```text
chat.turn                    (root span, 5.51s)
└── llm.chat                 (generation, 5.49s, 2,838 tokens)
```

一次报告重试的典型树：

```text
report.generate              (root span, 27.95s, ERROR llm_rate_limited)
├── llm.report               (429, ERROR)
├── llm.report               (429, ERROR)
└── llm.report               (429, ERROR)
```

## 本机配置

- Langfuse server：`4.88.0`，Web/API `http://127.0.0.1:12795`，容器 `p5-langfuse-langfuse-web-1`。这是 P5 起的共享实例，P1/P2/P4/P5 统一指向它，不再各自单开页面。
- 共享实例当前只绑 `127.0.0.1`，局域网地址 `http://192.168.3.247:12795` 默认不可访问；如需局域网访问，要把 P5 compose 的 `127.0.0.1:${LANGFUSE_PORT}:3000` 改成 `0.0.0.0`，会暴露健康观测数据，需另行确认。
- Python SDK：`langfuse==5.2.0`（v5 SDK 使用 OTel events，要求 v4 server）。
- Langfuse 项目：`p1-slimtrack`，环境标签 `p1-local`。
- 宿主机脚本直接用 `LANGFUSE_BASE_URL=http://127.0.0.1:12795`；API 容器用 compose 注入的 `http://host.docker.internal:12795`，并带 `extra_hosts: host.docker.internal:host-gateway`，兼容 Linux 宿主。

`.env` 需要的变量（密钥只放本地，不提交）：

```dotenv
LANGFUSE_ENABLED=true
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=http://127.0.0.1:12795
LANGFUSE_BASE_URL_DOCKER=http://host.docker.internal:12795
LANGFUSE_ENVIRONMENT=p1-local
LANGFUSE_RELEASE=p1d-local
LANGFUSE_CAPTURE_CONTENT=true
LANGFUSE_MAX_TEXT_CHARS=4000
OTEL_SERVICE_NAME=slimtrack-api
```

## 降级与隐私

- 没有 key、SDK 未安装、Langfuse 不可达：`backend/agent/tracing.py` 返回 no-op handle，不抛异常，不阻塞启动。
- 启动时 `auth_check()` 只记录状态；`/ready` 的 `tracing` 字段暴露 `enabled / initialized / auth_ok / last_error`，不含密钥。
- 导出前统一走 `mask`：`api_key`、`password`、`token`、`authorization` 等键置为 `***`，`sk-lf-...` / `Bearer ...` 形态的字符串也会被替换。
- Prompt / 回复默认最多保留 4000 字符；报告上下文和用户档案不会完整落到 Langfuse。需要完全关闭内容采集时设 `LANGFUSE_CAPTURE_CONTENT=false`。
- `LLM_API_KEY`、Bailian key、JWT secret 从不写入 trace。

## 验证结果（2026-11-30）

在本机 `p1-slimtrack` 项目里实际触发并核对过：

| Trace | 结果 | 时长 | Token | 说明 |
|---|---|---:|---:|---|
| `chat.turn` 成功 | DEFAULT | 5.51s | 2,838 | 根 span 5.51s，`llm.chat` 5.49s，父子关系正确 |
| `chat.turn` 上游 429 | WARNING | 2.36s | — | 两次 generation 均 ERROR，根 span 标记降级 |
| `report.generate` 成功 | DEFAULT | 15.06s | 3,161 | 报告接口返回 401 字符，`llm.report` 15.05s |
| `report.generate` 连续 429 | ERROR | 27.95s | — | 三次重试同根；该条为修复前 `unknown_service` 测试 trace，核验后已清理 |

核对字段包括：`trace_id / span_id / parent_span_id`、`name / type`、`provided_model_name`、`usage_details`、`level / status_message`、`user_id / session_id / tags / environment / release`、`service_name=slimtrack-api`。未发现密钥泄漏。

## 排查过的 trace 异常

1. **mask 回调签名错误**：SDK 以 `mask(data=...)` 调用，最初写成 `mask(value)`，导致早期 smoke trace 显示 `<fully masked due to failed mask function>`。已改为 `mask(data)` 并清理测试 trace。
2. **负 latency**：本机 `w32tm` 使用 Local CMOS Clock，长时间 LLM 调用期间墙钟发生跳变，OTel 时间戳出现 `-0.55s` / `-6.9s`。`tracing.py` 现在用 `perf_counter_ns` 锚定单调时钟，再映射到墙钟时间，span 时长不再受系统对时影响。
3. **service name 是 `unknown_service:python`**：已注入 `OTEL_SERVICE_NAME=slimtrack-api`，UI 可直接按服务筛选。
4. **模型返回空内容但 generation 仍是 DEFAULT**：现在空回复标为 `WARNING`，报告根 span 仍按 `report_generation_failed` 标 `ERROR`，两者语义分开。
5. **v4 的 `/api/public/traces` 返回 404**：该实例运行在 `events_only` 模式，旧查询接口不可用；验证走 Langfuse UI、`/api/public/v2/observations` 或 ClickHouse `events_full`。不要据此判断“没接上”。

## 快速核对

```bash
# 启动状态
curl -s http://127.0.0.1:12401/ready | jq .tracing

# 容器日志
docker logs slimtrack-mcp 2>&1 | grep 'langfuse='

# 最近 observation（v4 可用）
curl -s -u "$LANGFUSE_PUBLIC_KEY:$LANGFUSE_SECRET_KEY" \
  'http://127.0.0.1:12795/api/public/v2/observations?limit=20' | jq '.data[] | {name,type,level,usageDetails}'

# 完整输入/输出在 events_full，events_core 只保留 200 字符预览
docker exec p5-langfuse-clickhouse-1 clickhouse-client \
  --query "SELECT name,type,level,provided_model_name,usage_details FROM events_full WHERE user_id='<tenant>' ORDER BY start_time"
```

UI：`http://127.0.0.1:12795` → 项目 `p1-slimtrack` → Tracing，环境筛选 `p1-local`。同一页面里也能看到 P2/P4/P5 的项目，按项目和环境区分。

## 已知限制

- 上游 LLM 配额很紧，真实请求经常 429；trace 会把每次失败和重试如实记录，不代表 tracing 故障。
- 报告在 worker 线程生成，根 span 也在 worker 线程创建；HTTP 请求提前返回 202 时，trace 仍会完整落库。
- Langfuse 的 trace 删除是异步的，UI 可能短暂保留已删除行。
- 模型价格未在 Langfuse 配置，`cost` 显示 `no cost`；token 用量是准确的。
