# SlimTrack 架构说明

> 适用版本：`1.3.0`（2026-12-01 复核）。本文只描述**当前行为**；与代码或测试冲突时，以 `backend/` 和 `run_tests.py` 为准。

![系统架构](../assets/architecture.svg)

## 1. 设计目标

SlimTrack 把一组分散的健康记录能力做成可长期维护的底座，而不是一次性演示页面。架构遵循五条边界：

1. **入口单一**：浏览器只访问 Web 入口，静态资源与 API 共用同一个源。
2. **身份可信**：租户身份由服务端从 JWT 派生，客户端传入的 `user_id` 不作为授权依据；匿名演示使用受限的 `scope=demo` 短期 token。
3. **存储单后端**：业务层依赖仓储接口，当前唯一后端是 PostgreSQL；文件/SQLite 后端已移除，`STORAGE_BACKEND=file` 会直接报错。
4. **外部依赖可降级**：Redis、LLM、Langfuse 或外部检索不可用时，记录、查询和页面仍可用，相关能力按明确规则降级。
5. **工具可复用**：网页、MCP 客户端和脚本复用同一套 HTTP 业务层；MCP 不重新实现一套数据访问。

## 2. 组件划分

| 组件 | 代码位置 | 职责 |
|---|---|---|
| Web 入口 | `deploy/nginx/web.conf`、`SlimTrack.html`、`SlimTrack_files/` | 静态页面、同源代理、请求体大小限制；限流与安全响应头由应用中间件负责 |
| API 服务 | `backend/main.py` | 路由注册、中间件、应用启动与静态页入口 |
| 健康助手 | `backend/agent/` | 对话、HITL、运动建议、报告、联网搜索、trace 与 LLM 调用 |
| 多租户 API | `backend/api/v2.py` | 鉴权快照、事件、缓存统计、报告任务 |
| 身份与安全 | `backend/core/auth.py`、`backend/core/identity.py`、`backend/core/security.py` | JWT、PBKDF2、身份派生、限流、安全头、审计 |
| 配额 | `backend/core/quotas.py` | LLM 每日调用次数与事件条数上限；不是 token 预算 |
| 存储 | `backend/db/` | PostgreSQL 存储、迁移与默认数据 |
| 缓存 | `backend/core/cache/` | L1 TTL + LRU、Redis L2、singleflight、预热 |
| 报告任务 | `backend/agent/report.py` | 报告排队、2 并发 + 32 队列、状态查询与 6h 结果缓存 |
| MCP | `backend/mcp_server/`、`slimtrack_mcp.py` | 28 个工具、7 个资源、4 个 Prompt 与 stdio 入口 |
| 可观测 | `backend/agent/tracing.py`、`backend/core/metrics.py` | Langfuse v4 trace / generation、Prometheus 指标与 `/ready` 状态 |
| 监控 | `deploy/nginx/monitor.conf` | 只读转发 `/health`、`/ready`、`/metrics` |
| 数据迁移 | `backend/db/alembic/`、`backend/db/migrations.py` | Alembic 版本与启动迁移检查 |

## 3. 请求链路

### 3.1 页面与普通 API

```text
Browser
  -> Nginx :12301
     -> static SlimTrack.html / SlimTrack_files
     -> proxy /api/* and legacy routes
        -> FastAPI :8001（宿主 12401）
           -> middleware
              GZip -> RequestLog -> Metrics -> StaticCache
              -> CORS -> RateLimit -> SecurityHeaders -> route
           -> identity（Bearer JWT -> user_id）
           -> storage abstraction
              -> PostgreSQL
              -> Redis (cache / rate limit / JWT denylist)
```

- Nginx 只挂载 `SlimTrack.html` 和 `SlimTrack_files/`，不挂载仓库根目录，避免 `.env`、日志和备份被 HTTP 读取；`client_max_body_size` 为 256k。
- 普通限流默认 600 次/分钟，认证路由默认 30 次/分钟；应用层同时使用本地 deque 与 Redis ZSET 做跨副本滑动窗口。
- v1 与 v2 的账号路由都从 Bearer JWT 派生身份；v2 在数据库事务里设置 RLS 上下文。生产默认 `V1_AUTH_MODE=jwt`，只有隔离测试栈为兼容旧夹具才显式设 `legacy`，生产环境不得设置。v1 的匿名演示只接受 `scope=demo` 的短期 token，且只能访问 `default` 租户。
- 普通记录接口不依赖 LLM。没有配置模型密钥时，AI 路由返回明确的 503，其余功能继续工作。
- `/health` 只表示进程存活；`/ready` 检查存储、RLS、缓存与数据库迁移状态。

### 3.2 健康助手：一次聊天请求

```text
POST /api/v2/chat or /chat
  -> JWT 身份 + 每日 LLM 调用配额（默认 300 次/天/租户）
  -> get_agent(user_id)：LRU 64 个、TTL 1800s
  -> HITL 规则闸门（9 类，pending 30 分钟）
  -> 检索门控（命中才调百炼 WebSearch MCP）
  -> prompt 组装（画像 + 最近 20 条历史 + 本轮用户数据，上限 20000 字符）
  -> LLM 调用（DeepSeek Flash，短 300 / 详 1500 token，90s 超时）
  -> 剥离结构化动作 + 追加对话历史
  -> 返回 reply / sources / action / awaiting_reply / hitl_category
```

关键边界：

- 当前聊天上下文由“用户档案 + 最近 20 条对话 + 前端本轮提交的今日数据”组成；本轮数据只进 prompt，不写入历史。
- HITL 在模型调用前执行：首次命中敏感问题时只返回追问，不调用模型；急症/自伤直接给安全回复；用户补充后合并原问题再继续。
- 联网检索只在关键词命中外部事实时触发；默认取 5 条、缓存 600s、15s 超时，失败返回空，不阻断回答。
- 聊天没有全局 LLM 并发闸门；治理手段是 90s 超时、429/空回复短期重试、每日调用配额和上游限流。报告任务才有独立的有界队列。

### 3.3 健康助手：异步报告任务

```text
POST /api/v2/ai-health-report
  -> 生成 14 天事实上下文（画像、体重、营养、睡眠、训练、血糖、HRV、用药、天气）
  -> 按 detailed/brief 组装 prompt
  -> data_signature + 6h 结果缓存
  -> ReportCoordinator：同签名合并；2 并发 + 32 队列
  -> worker：再查配额 -> LLM -> done / failed
  -> 20s 内完成直接返回；否则 202 + report_id
  -> 前端每 1.5s 轮询，最多 240s
```

- 报告任务状态为 `queued | running | done | failed`；任务记录在进程内保留 600s，服务重启会丢未完成任务，但结果缓存可由下一次请求重建。
- 429 按 6–30s 退避，最多 3 次；超时返回 504，空回复返回 503；成功报告由服务端追加固定免责声明。
- 报告路径不读聊天历史，避免两份并发报告交错写对话记忆。

### 3.4 MCP

```text
Claude Desktop / Codex / IDE agent
  -> stdio MCP server（默认）
  -> HTTP call to the local API
  -> same service layer as the web app
```

- 服务名 `SlimTrack Health Assistant`；默认 stdio，FastMCP 同时配置 HTTP/SSE `11161`，但主运行路径是 stdio。
- 工具面：**28 个工具**（19 只读 + 6 写入 + 3 AI）、**7 个资源**（1 个静态 + 6 个 URI 模板）、**4 个 Prompt**。
- MCP 不直接连接数据库或 Redis；每次工具调用按租户即时签发 300s `scope=mcp` JWT，再回调 HTTP API。这样工具权限、租户上下文和审计口径与网页端保持一致。
- MCP 只提供工具面，不替客户端做规划；调用顺序由 Claude/Codex 等客户端决定。

### 3.5 共享数据底座

```text
P1 SlimTrack      ─┐
                   ├─ shared-postgres :12500  (db_p1 / u_p1)
另一个本地服务     ─┘
                   └─ shared-redis    :12600  (P1 使用 DB 0)
```

共享模式只替换数据层，应用代码和 API 不变。P1 默认自带数据层使用 `12501` / `12601`；接入共享底座后使用同机 P2 提供的 `shared-postgres` / `shared-redis`，原自带数据层保留可回滚。

## 4. 数据模型

| 表 / 结构 | 用途 | 关键设计 |
|---|---|---|
| `app_users` | 账号、状态与租户配额 | 软删除、`status`、事件/LLM 配额列；无 RLS，身份查询在仓储层按 `user_id` 约束 |
| `user_profiles` | 用户档案与偏好 | JSONB，GIN 索引，适合频繁演进的字段 |
| `health_events` | 体重、饮食、饮水、运动、睡眠等事件 | 单行追加，复合索引覆盖租户 + 类型 + 时间；事件时间当前为 TEXT |
| `nutrition_logs` / `sleep_logs` | 营养 / 睡眠明细 | 追加行，按 `(user_id, log_date)` 建普通索引；读取时按日期/餐次取最新或聚合，不是一天一行覆盖 |
| `conversation_messages` | 对话历史 | 独立表，追加 + 裁剪；DB 保留约 60 条，Agent 只读最近 20 条 |
| `tenant_audit` | 鉴权与租户操作审计 | 带 `request_id`，可回溯到结构化日志 |
| `content_versions` | 提示词/话术版本 | 每个 `kind + content_key` 一个 active 版本，可发布/回滚 |
| `alembic_version` | 迁移版本 | 启动时检查，缺失时给出明确错误 |
| `kanban_state` | 可选单用户看板状态 | 单行 JSONB + `rev` 乐观锁，独立静态 key 保护 |

租户隔离采用“共享表 + `tenant_id` + RLS”。应用连接使用 `NOSUPERUSER`、`NOBYPASSRLS` 的最小权限角色；DDL 使用 owner 连接。`/ready` 直接报告 `rls_enforced`，避免配置错误静默上线。

## 5. 缓存、限流与降级

- **L1**：进程内 TTL + LRU（256 项、默认 120s），挡住同一进程内的高频重复读。
- **L2**：Redis，跨进程/副本共享；写库后失效对应 key，TTL 作为最终兜底。
- **singleflight**：热点 key 过期时只允许一个请求回源，其余等待同一结果。
- **限流**：本地 deque 先做快速筛查，Redis ZSET 做跨副本滑动窗口；认证、普通 API 和 LLM 路由使用不同桶。
- **报告任务队列**：报告任务内部 2 个工作线程 + 32 个排队位，超出返回 503；这是报告任务的有界队列，不是聊天的全局并发限制。
- **配额**：每租户默认 300 次 LLM 调用/天、20000 条事件；计数器是非原子的读-改-写，按当前单 API 进程 + 进程锁设计，不承诺多副本严格配额。
- **降级**：Redis 不可用时退回 L1 和进程内限流；LLM 不可用时返回可读提示，不影响记录与查询；Langfuse 不可用时 trace 自动 no-op。

## 6. 部署形态

| 形态 | 文件 | 适用场景 |
|---|---|---|
| 自带数据层 | `docker-compose.yml` | 单机完整演示，启动自己的 PostgreSQL / Redis |
| 共享数据层 | `deploy/compose/docker-compose.shared.yml` | 同机已有共享底座，P1 只启动应用与入口 |
| 隔离测试 | `deploy/compose/docker-compose.test.yml` | 不触碰业务库的回归测试，使用 91 尾号端口 |
| 未来云部署 | `docs/engineering/DEPLOY_TENCENT_CLOUD.md` | 方案参考，当前未对云端做变更 |

生产部署应恢复私有数据网络、移除数据库/缓存的宿主端口发布、启用 TLS，并把密钥放入部署平台的 secret 管理，而不是提交到仓库。

## 7. 关键取舍

| 取舍 | 选择 | 原因 |
|---|---|---|
| 单体还是微服务 | 单体应用 + 清晰模块边界 | 当前规模下减少部署与联调成本，后续可按报告、MCP 拆分 |
| JSONB 还是宽表 | 画像用 JSONB，事件用行表 | 画像字段变化快；事件需要追加、索引和裁剪 |
| 共享表还是一租户一库 | 共享表 + RLS | 运维简单，适合当前租户量；更大规模再考虑分区 |
| 本地缓存还是全 Redis | L1 + L2 | L1 降低延迟，L2 提供跨副本一致性 |
| 报告同步还是异步 | 异步任务 + 状态查询 | 避免长请求占满 worker，前端可恢复 |
| 演示素材是否进产品 | 源材料不进镜像；构建后的单页随本地镜像提供 | `demo/_src`、录像和旧原型留在忽略目录；`demo/demo.html`、`interview/index.html` 是后端可选页面路由，缺失时返回 404，不影响产品主链路 |

## 8. 当前边界

- **不是自主 Agent**：没有 planner、多步工具编排、自我反思或子 Agent；规划在调用它的客户端，服务端负责约束、证据和可恢复性。
- **报告状态不持久化**：`ReportCoordinator` 的任务表在进程内，重启丢未完成任务；6h 结果缓存可减少重复生成。
- **聊天无全局并发闸门**：高并发下依赖上游限流、90s 超时、每日配额和单进程部署；扩多副本前应补分布式并发控制。
- **MCP 不支持资源订阅和长任务进度**：未实现 `resources/subscribe` / `progress`；资源更新靠客户端重新读取。
- **配额不是严格全局计数**：当前实现是进程锁 + L1/Redis 缓存，多副本下会出现少量漂移；防滥用上限，不是计费口径。

产品代码和公开文档进入版本控制；演示录像、旧原型与本地准备材料留在忽略目录。构建后的 `demo/demo.html`、`interview/index.html` 是可选页面路由，会随本机镜像提供，但页面源材料和录像不进镜像。
