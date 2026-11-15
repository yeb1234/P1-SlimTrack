# 日志

## 为什么有这一页

在加这套东西之前，`docker logs` 里只有启动日志，**没有一个请求日志**。出 500 的时候没有任何堆栈，只能本地复现才看得到。这不是"日志姿势不够优雅"，是**生产环境无法排障**。

现在的状态：每个请求一行，带 request_id、耗时、状态、IP；异常带完整堆栈。

## 一行日志长什么样

```
22:54:58 INFO    [19b4be849340] GET /api/v1/users/demo_glp1/snapshot -> 200 (20.8ms) ip=172.23.0.1
22:54:58 WARNING [bf3877a8eb2f] GET /nope -> 404 (0.5ms) ip=172.23.0.1
22:55:31 ERROR   [a1c3e5f7b9d2] GET /api/v1/users/x/snapshot -> 500 (2.1ms) ip=172.23.0.1
Traceback (most recent call last):
  File "backend/main.py", line 512, in chat
    ...
RuntimeError: ...
```

| 部分 | 含义 |
|---|---|
| `[19b4be849340]` | request_id（12 位），同时回传在 `X-Request-ID` 响应头 |
| `-> 200` | HTTP 状态 |
| `(20.8ms)` | 服务端处理耗时（不含网络） |
| `ip=` | 调用方 IP（`TRUST_PROXY_HEADERS=true` 时取 XFF） |

## 级别约定

| 级别 | 用途 |
|---|---|
| INFO | 2xx 请求；状态变化（启动、迁移完成） |
| WARNING | 4xx（客户端错误）、限流触发 |
| ERROR | 5xx，带堆栈 |
| 审计日志 | 独立 logger `slimtrack.audit`，记录注册/登录失败/注销/配额超限 |

**探活端点不记录**：`/health`、`/ready`、`/metrics`。监控每几秒打一次，记了会把真实流量淹没。

## 输出位置

| 目标 | 说明 |
|---|---|
| stdout | `docker logs` 可见（容器内） |
| `/app/logs/app.log` | 挂载卷 `./logs`，10MB × 3 轮转 |
| Docker json-file | 10MB × 3 轮转（compose 已配） |

宿主机直接看：

```bash
tail -f logs/app.log
```

## 排查手册

```bash
# 某个用户的全部请求（没有 user 维度时按 IP 或时间）
grep "172.23.0.1" logs/app.log | tail -20

# 只看失败
grep -E "-> (4|5)[0-9][0-9]" logs/app.log

# 按 request_id 追一次调用（用户报错时最有用）
grep "19b4be849340" logs/app.log

# 慢请求（>500ms，需要 awk）
awk -F'[()]' '/->/ {split($2,a,"ms"); if (a[1]+0 > 500) print}' logs/app.log
```

## 配置

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `LOG_FORMAT` | `text` | `json` 时每行一个 JSON，适合采集 |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `LOG_FILE` | 空 | 配了才写文件；容器内设为 `/app/logs/app.log` |

JSON 格式示例：

```json
{"ts":"2026-11-16T06:54:58.123+00:00","level":"INFO","logger":"slimtrack.request","msg":"GET /api/v1/... -> 200 (20.8ms) ip=172.23.0.1","rid":"19b4be849340","method":"GET","path":"/api/v1/...","status":200,"duration_ms":20.8}
```

## 一个必须记住的坑

**uvicorn 的 `dictConfig(disable_existing_loggers=True)` 会禁用导入时已存在的 logger。**

现象：中间件明明执行了（响应头有 `X-Request-ID`），日志一行不出，也没有任何报错。

原因：`backend.request_log` 在 import 时创建了 `slimtrack.request`，随后 uvicorn 配置日志时把它标成 `disabled=True`，之后所有 `info()` 调用被静默丢弃。

修法（在 `logging_setup.setup_logging` 里）：

```python
for name in list(logging.root.manager.loggerDict):
    if name == "uvicorn.access":
        continue
    logging.getLogger(name).disabled = False
```

并且 `ensure_logging()` 在每个请求入口做一次廉价自检（几次属性读取），因为 uvicorn 可能在应用配置**之后**才应用自己的配置。

同类问题的排查方法：直接打印 `logger.disabled`，别猜。

## 没有做的事

| 项 | 为什么 |
|---|---|
| ELK / Loki 集群 | 单机部署，`docker logs` + 文件轮转够用。真要多机再上 Loki（Grafana 一套比 ELK 轻） |
| 全链路 tracing（OTel） | 有 request_id 已能串起单服务调用；跨服务追踪等有第二个服务再说 |
| 日志脱敏自动化 | 只对明显的敏感字段名（password/token/...）做遮蔽。全量脱敏容易把排查需要的信息也删掉 |
| 按用户维度聚合 | 请求日志里没有 user_id（避免每请求解析 token）。需要时从审计日志查 |
