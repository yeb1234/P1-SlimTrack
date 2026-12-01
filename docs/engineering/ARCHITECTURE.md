# SlimTrack 架构说明

![系统架构](../assets/architecture.svg)

## 1. 设计目标

SlimTrack 的目标是把一组分散的健康记录能力做成可长期维护的底座，而不是一次性演示页面。架构遵循四条边界：

1. **入口单一**：浏览器只访问 Web 入口，静态资源与 API 共用同一个源。
2. **身份可信**：租户身份由服务端从 JWT 派生，客户端传入的 `user_id` 不作为授权依据。
3. **数据可替换**：业务层依赖存储抽象，文件后端与 PostgreSQL 后端共享同一组接口。
4. **外部依赖可降级**：Redis 或 LLM 不可用时，记录、查询和页面仍可用，相关能力按明确规则降级。

## 2. 组件划分

| 组件 | 代码位置 | 职责 |
|---|---|---|
| Web 入口 | `deploy/nginx/web.conf`、`SlimTrack.html`、`SlimTrack_files/` | 静态页面、同源代理、限流、安全响应头 |
| API 服务 | `backend/main.py` | 路由注册、中间件、应用启动与静态页入口 |
| 健康助手 | `backend/agent/` | 对话、HITL、运动建议、报告、联网搜索与 LLM 调用 |
| 多租户 API | `backend/api/v2.py` | 鉴权快照、事件、缓存统计、报告任务 |
| 身份与安全 | `backend/core/auth.py`、`backend/core/security.py` | JWT、PBKDF2、限流、安全头、审计 |
| 配额 | `backend/core/quotas.py` | 调用次数、token 预算、事件配额 |
| 存储 | `backend/db/` | 文件后端、PostgreSQL 后端、迁移与默认数据 |
| 缓存 | `backend/core/cache/` | L1 TTL + LRU、Redis L2、singleflight、预热 |
| 报告任务 | `backend/agent/report.py` | 报告排队、并发控制、状态查询与缓存 |
| MCP | `backend/mcp_server/`、`slimtrack_mcp.py` | 工具、资源、提示词与 stdio 入口 |
| 可观测 | `backend/agent/tracing.py`、`backend/core/metrics.py` | Langfuse v4 trace / generation、Prometheus 指标与 `/ready` 状态 |
| 监控 | `deploy/nginx/monitor.conf` | 只读转发 `/health`、`/ready`、`/metrics` |
| 数据迁移 | `backend/db/alembic/`、`backend/db/migrations.py` | Alembic 版本与启动迁移 |

## 3. 请求链路

### 3.1 页面与普通 API

```text
Browser
  -> Nginx :12301
     -> static SlimTrack.html / SlimTrack_files
     -> proxy /api/* and legacy routes
        -> FastAPI :8001
           -> storage abstraction
              -> PostgreSQL
              -> Redis (cache / rate limit)
```

- Nginx 只挂载 `SlimTrack.html` 和 `SlimTrack_files/`，不挂载仓库根目录，避免 `.env`、日志和备份被 HTTP 读取。
- API 的宿主端口默认只绑 `127.0.0.1`；Web 入口是唯一默认对局域网开放的端口。
- 普通记录接口不依赖 LLM。没有配置模型密钥时，AI 路由返回明确的 503，其余功能继续工作。

### 3.2 健康助手与报告

```text
POST /chat or /ai-health-report
  -> auth / quota / rate limit / LLM concurrency gate
  -> build profile + recent events context
  -> LLM provider
  -> persist conversation / report job
  -> invalidate relevant cache entries
```

- 每次模型调用都计入按租户的 token 预算；预算检查在调用前执行，避免“先花钱再报错”。
- 报告任务有独立并发协调器，状态包括排队、运行、完成和失败；前端轮询任务状态而不是长时间占用请求线程。
- Prompt 长度、超时、重试次数和最大输出均由配置控制，不散落在业务代码中。

### 3.3 MCP

```text
Claude Desktop / Codex / IDE agent
  -> stdio MCP server
  -> HTTP call to the local API
  -> same service layer as the web app
```

MCP 不直接连接数据库或 Redis，复用 API 的业务能力。这样工具权限、租户上下文和审计口径与网页端保持一致。

### 3.4 共享数据底座

```text
P1 SlimTrack      ─┐
                   ├─ shared-postgres :12500  (每个服务独立数据库)
另一个本地服务     ─┘
                   └─ shared-redis    :12600  (每个服务独立 DB)
```

共享模式只替换数据层，应用代码和 API 不变。每个项目使用独立数据库、角色和 Redis DB，避免 key 与表空间互相污染。

## 4. 数据模型

| 表 / 结构 | 用途 | 关键设计 |
|---|---|---|
| `app_users` | 账号、状态与租户配额 | 软删除、`status`、事件/LLM 配额列 |
| `user_profiles` | 用户档案与偏好 | JSONB，GIN 索引，适合频繁演进的字段 |
| `health_events` | 体重、饮食、饮水、运动、睡眠事件 | 单行追加，复合索引覆盖租户 + 类型 + 时间 |
| `nutrition_logs` / `sleep_logs` | 每日营养 / 睡眠明细 | 按天唯一约束 + 更新，供日报与趋势聚合 |
| `conversation_messages` | 对话历史 | 独立表，追加 + 裁剪，避免整段 JSONB 重写 |
| `tenant_audit` | 鉴权与租户操作审计 | 带请求 ID，可回溯到结构化日志 |
| `content_versions` | 提示词/话术版本 | 每个 `kind + content_key` 一个 active 版本，可发布/回滚 |
| `alembic_version` | 迁移版本 | 启动时检查，缺失时给出明确错误 |
| `kanban_state` | 可选单用户看板状态 | 单行 JSONB + `rev` 乐观锁 |

租户隔离采用“共享表 + `tenant_id` + RLS”。应用连接使用 `NOSUPERUSER`、`NOBYPASSRLS` 的最小权限角色；DDL 使用 owner 连接。`/ready` 直接报告 `rls_enforced`，避免配置错误静默上线。

## 5. 缓存、限流与降级

- **L1**：进程内 TTL + LRU，挡住同一进程内的高频重复读。
- **L2**：Redis，跨进程/副本共享；写库后失效对应 key，TTL 作为最终兜底。
- **singleflight**：热点 key 过期时只允许一个请求回源，其余等待同一结果。
- **限流**：本地 deque 先做快速筛查，Redis ZSET 做跨副本滑动窗口；认证、普通 API 和 LLM 路由使用不同桶。
- **LLM 并发闸门**：小内存主机上限制同时运行的模型调用，超出直接返回 503，而不是把请求排队到 OOM。
- **降级**：Redis 不可用时退回 L1 和进程内限流；LLM 不可用时返回可读提示，不影响记录与查询。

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
| 演示素材是否进产品 | 源材料不进镜像；构建后的单页随本地镜像提供 | `demo/_src`、`_shots`、录像和旧原型留在忽略目录；`demo/demo.html`、`interview/index.html` 是后端可选页面路由，缺失时返回 404，不影响产品主链路 |

产品代码和公开文档进入版本控制；演示录像、旧原型与本地准备材料留在忽略目录。构建后的 `demo/demo.html`、`interview/index.html` 是可选页面路由，会随本机镜像提供，但页面源材料和录像不进镜像。
