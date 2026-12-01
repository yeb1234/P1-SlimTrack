<p align="center">
  <img src="docs/assets/brand/slimtrack-mark.svg" width="84" alt="SlimTrack logo">
</p>

<h1 align="center">SlimTrack</h1>

<p align="center">
  <strong>面向体重、饮食、睡眠与运动管理的自托管健康平台</strong><br>
  单一健康助手 · 结构化健康数据 · 多租户隔离 · Docker Compose 部署
</p>

<p align="center">
  中文 · <a href="README_EN.md">English</a> · <a href="docs/engineering/ARCHITECTURE.md">架构说明</a> · <a href="docs/README.md">文档地图</a>
</p>

![SlimTrack 系统架构](docs/assets/architecture.svg)

## 项目简介

SlimTrack 是一套可本地或私有环境部署的健康管理系统。它把体重、饮食、饮水、睡眠、运动等日常记录集中到一个工作台，并通过健康助手生成建议和报告。项目把健康数据、身份边界、缓存、限流和部署链路放在同一个可复用底座里，前端只是其中一个入口。

当前版本为 **1.3.0**，采用单体仓库组织：静态单页前端、FastAPI 后端、PostgreSQL + Redis 数据层，以及独立的 MCP 服务入口。默认使用 Docker Compose 一键启动；也支持在同一台机器上与其他服务共用一套 PostgreSQL / Redis 实例。版本号规则见 [docs/engineering/VERSIONING.md](docs/engineering/VERSIONING.md)。

## 主要能力

- **健康概览**：体重、目标体重、BMI、TDEE、建议摄入、体重预测和阶段性进度。
- **日常记录**：体重、饮食、饮水、睡眠、运动、身体状态与偏好设置。
- **健康助手**：围绕用户画像和历史数据回答问题，提供运动建议和个性化健康报告。
- **敏感问题 HITL**：急症/自伤先给安全处置；用药、孕哺、极端节食等症状先反问关键信息，等用户补充后再回答。
- **结构化 API**：用户快照、档案、身体状态、习惯、饮食偏好和健康事件流。
- **多租户与权限**：JWT 鉴权、服务端派生身份、PostgreSQL 行级安全（RLS）和租户审计。
- **MCP 集成**：向 Claude Desktop、Codex 等客户端暴露业务工具、资源和提示词。
- **运行保障**：请求限流、报告任务 2+32 有界队列、每租户每日 LLM 调用配额、结构化日志、健康检查和只读监控探针。
- **缓存与降级**：进程内 L1 + Redis L2，Redis 不可用时自动退回单机模式，不阻塞主流程。

## 界面预览

以下截图来自本地 Docker Compose 实际运行页面（admin 演示数据，2026-11-27）。

<p align="center">
  <img src="docs/assets/screenshots/dashboard.png" width="100%" alt="健康概览与体重趋势">
</p>

<p align="center">
  <img src="docs/assets/screenshots/report.png" width="49%" alt="健康报告与阶段复盘">
  <img src="docs/assets/screenshots/sleep.png" width="49%" alt="睡眠记录与阶段分析">
</p>

<p align="center">
  <img src="docs/assets/screenshots/chat.png" width="72%" alt="健康助手对话面板">
</p>

## 系统架构

SlimTrack 按“入口层 / 应用层 / 数据层”拆分，浏览器只访问 Nginx 入口；静态页面和 API 共用同一个源，后端服务不直接暴露给公网。

| 层 | 组件 | 职责 |
|---|---|---|
| 入口层 | `slimtrack-web`（Nginx） | 提供静态页面、同源转发和请求体大小限制；限流与安全响应头由应用中间件负责 |
| 应用层 | `slimtrack-mcp`（FastAPI） | 鉴权、健康数据 API、助手与报告任务、MCP 工具、审计与配额 |
| 数据层 | PostgreSQL | 用户档案、事件流、对话、审计和迁移版本 |
| 缓存层 | Redis | L1/L2 缓存、分布式限流、JWT 吊销名单和配额缓存 |
| 外部服务 | LLM Provider | 聊天、运动建议和健康报告生成 |
| 可观测 | Langfuse v4（OTel） | 请求 trace、LLM generation、token 用量、错误与租户会话 |
| 运维层 | `slimtrack-monitor` | 只读转发 `/health`、`/ready`、`/metrics` |

更完整的请求链路、数据模型和设计取舍见 [docs/engineering/ARCHITECTURE.md](docs/engineering/ARCHITECTURE.md)。

## 技术栈

| 分类 | 技术 |
|---|---|
| 前端 | 单页 HTML / CSS / JavaScript、Chart.js、同源 API 调用 |
| 后端 | Python 3.11、FastAPI、Pydantic、SQLModel / SQLAlchemy、psycopg |
| 数据 | PostgreSQL 16、JSONB、行级安全、Alembic 迁移 |
| 缓存 | Redis 7、TTL + LRU、singleflight、滑动窗口限流 |
| AI / Agent | OpenAI 兼容 LLM API、MCP stdio server、结构化报告任务 |
| 可观测 | Langfuse v4、OpenTelemetry SDK 5.x、trace / generation / usage |
| 部署 | Docker Compose、Nginx、健康检查、结构化日志 |

## 快速开始

前置条件：Docker Desktop / Docker Engine、Docker Compose v2。

```bash
git clone git@github.com:yeb1234/P1-SlimTrack.git
cd P1-SlimTrack
cp .env.example .env
```

至少填写以下配置后再启动：

- `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`：聊天和报告使用；不填也能启动，AI 接口会返回 503。
- `JWT_SECRET`：生产环境必须替换。
- `POSTGRES_PASSWORD`、`APP_DB_PASSWORD`、`REDIS_PASSWORD`：数据库与缓存口令，三项不要复用。
- `ADMIN_TOKEN`：需要管理接口时填写；留空则管理路由默认关闭。
- `LANGFUSE_PUBLIC_KEY`、`LANGFUSE_SECRET_KEY`：可选；不填则 tracing 自动 no-op，不影响业务。本机共享 Langfuse 默认地址 `http://127.0.0.1:12795`，容器内通过 `host.docker.internal:12795` 访问。

```bash
docker compose up -d --build
```

Windows 本机也可以直接双击根目录 `start_all.bat`：脚本会启动 Docker Desktop、执行 compose、等待 `/ready` 和前端首页，再打开浏览器。

启动后访问：

- Web 工作台：<http://127.0.0.1:12301/>
- API 健康检查：<http://127.0.0.1:12401/health>
- 就绪检查：<http://127.0.0.1:12401/ready>
- 监控探针：<http://127.0.0.1:12701/health>

### 端口约定

| 服务 | 容器 | 宿主端口 | 默认绑定 |
|---|---|---:|---|
| Web | `slimtrack-web` | `12301` | `0.0.0.0` |
| API | `slimtrack-mcp` | `12401` | `127.0.0.1` |
| PostgreSQL | `slimtrack-pg` | `12501` | `127.0.0.1` |
| Redis | `slimtrack-redis` | `12601` | `127.0.0.1` |
| Monitor | `slimtrack-monitor` | `12701` | `127.0.0.1` |

默认只把 Web 入口开放给局域网；API、数据库、缓存和监控端口仅绑定本机，便于排障且不扩大暴露面。需要局域网演示时，应在明确授权后单独调整 compose 绑定，不要直接把数据端口暴露到公网。

## 共享 PostgreSQL / Redis

默认的 `docker-compose.yml` 会启动 SlimTrack 自带的 PostgreSQL 和 Redis。若同一台机器上已有共享底座，可改用：

```bash
cp .env.shared.example .env.shared
# 填入 P1_DB_PASSWORD、P1_APP_PASSWORD、SHARED_REDIS_PASSWORD
docker compose --project-directory . --env-file .env.shared -f deploy/compose/docker-compose.shared.yml up -d --build
```

共享模式下：

- SlimTrack 使用 `shared-postgres` 的 `db_p1`（owner `u_p1`，应用角色 `slimtrack_app`）。
- SlimTrack 使用 `shared-redis` 的 DB 0。
- 原 `docker-compose.yml` 保留，可随时回滚到自带数据层。

口令对齐、数据迁移和回滚步骤见 [docs/engineering/SHARED_DB_CUTOVER.md](docs/engineering/SHARED_DB_CUTOVER.md)。

## 数据与存储

- 默认 `STORAGE_BACKEND=postgres`；业务代码通过存储抽象访问数据，不直接依赖具体数据库驱动。
- 用户画像使用 JSONB 保存，健康事件、对话消息和租户审计使用独立表。
- 应用连接使用最小权限角色 `slimtrack_app`，DDL 使用 owner 连接；RLS 在数据库层提供租户隔离兜底。
- `/ready` 会报告数据库用户、RLS 状态和 Redis L2 连接状态。
- 本地数据库、SQLite 文件、向量索引、模型快照和备份文件不进入版本控制；仓库只保留迁移、种子数据和可重建配置。

数据库与缓存的设计取舍、并发问题和迁移过程见 [docs/engineering/DATABASE_AND_CACHE.md](docs/engineering/DATABASE_AND_CACHE.md)。

## 测试

在运行中的业务容器内执行：

```bash
docker exec slimtrack-mcp python run_tests.py
```

需要真实 LLM 的用例单独开启：

```bash
docker exec slimtrack-mcp python run_tests.py --llm
```

也可以使用隔离测试栈，避免污染业务库：

```bash
docker compose --project-directory . -f deploy/compose/docker-compose.test.yml up -d --build
docker compose --project-directory . -f deploy/compose/docker-compose.test.yml exec test-app python run_tests.py
docker compose --project-directory . -f deploy/compose/docker-compose.test.yml down -v
```

## 目录结构

```text
SlimTrack.html             单页前端入口
SlimTrack_files/           前端样式、脚本与本地 Chart.js
content/                   可版本化提示词、对话话术与固定文案
backend/
  main.py                  FastAPI 入口与路由注册
  agent/                   对话、HITL、报告、联网搜索、Langfuse tracing
  api/                     v1/v2、管理端、设备、看板路由
  core/                    配置、鉴权、安全、限流、日志、缓存、指标
  db/                      存储抽象、PostgreSQL/RLS、Alembic 迁移
  domain/                  食物/运动参考数据、天气、演示场景、内容版本
  mcp_server/              MCP 工具、资源与提示词
  tests/                   按环节分组的测试（agent/db/api/frontend/domain/core/integration）
  eval/                    离线评测集、评测 runner 与验收探针
logs/                       运行时日志
deploy/nginx/               Web 入口与只读监控配置
deploy/compose/             测试、共享与生产 overlay 的 compose 变体
scripts/                    迁移、基准、演示数据脚本
docs/engineering/           架构、接口、数据、部署与运维
docs/qa/                    性能与验收记录
docs/releases/              版本说明与交付历史
docs/retrospectives/        坑点、事故与工程复盘
docs/assets/                README 架构图、Logo 与界面截图
docs/deploy/                部署教程与桌面/移动端预览图
docker-compose.yml          自带 PG / Redis 的完整栈
start_all.bat              一键启动前端、后端与依赖
start_mcp.bat              MCP stdio 启动入口
deploy/compose/docker-compose.shared.yml  接共享 PG / Redis 的部署方式
deploy/compose/docker-compose.test.yml    隔离测试栈
```

仓库只保留产品源码、公开文档、配置模板和测试资产。本地演示素材、演示录像、旧原型、日志、数据库快照和向量索引均被忽略，不随仓库发布。

## API 与 MCP

核心接口包括：

```text
GET  /health                        健康检查
GET  /ready                         就绪检查
GET  /version                       产品版本与 API 版本
POST /chat                          健康助手对话
POST /ai-health-report              健康报告
POST /exercise-advice               运动建议
POST /nutrition-log                 饮食记录
POST /sleep-log                     睡眠记录
GET  /api/v1/users/{user_id}/snapshot
GET  /api/v2/profile
POST /api/v2/events
```

MCP 工具、资源和提示词说明见 [docs/engineering/mcp-tools.md](docs/engineering/mcp-tools.md)。设备接入契约见 [docs/engineering/DEVICE_API.md](docs/engineering/DEVICE_API.md)，多租户与 RLS 细节见 [docs/engineering/MULTI_TENANT.md](docs/engineering/MULTI_TENANT.md)。

账号级接口统一使用 `Authorization: Bearer <JWT>`：v1 和 v2 都从 token 派生身份，客户端传入的 `user_id` 不参与授权。无账号演示先调 `POST /api/v2/auth/demo` 换 `scope=demo` 的短期 token，它只能访问 `default` 演示租户。

聊天接口在敏感健康问题上会先反问并返回 `awaiting_reply=true`，等用户补充后再继续；范围、状态存储和接口字段见 [docs/engineering/HITL.md](docs/engineering/HITL.md)。

## 文档

- [架构说明](docs/engineering/ARCHITECTURE.md)
- [文档地图](docs/README.md)
- [坑点集合](docs/retrospectives/PITFALLS.md)
- [版本与发布规则](docs/engineering/VERSIONING.md)
- [数据库与缓存](docs/engineering/DATABASE_AND_CACHE.md)
- [MCP 工具](docs/engineering/mcp-tools.md)
- [设备接入](docs/engineering/DEVICE_API.md)
- [多租户与权限](docs/engineering/MULTI_TENANT.md)
- [性能与容量](docs/qa/PERFORMANCE.md)
- [日志与排障](docs/engineering/LOGGING.md)
- [Langfuse 可观测](docs/engineering/OBSERVABILITY.md)
- [敏感问题 HITL](docs/engineering/HITL.md)
- [数据库迁移](docs/engineering/MIGRATIONS.md)
- [端口与信任域](docs/engineering/PORTS_AND_TRUST_DOMAIN.md)
- [共享 PG / Redis 切换](docs/engineering/SHARED_DB_CUTOVER.md)
- [版本记录](docs/releases/)
- [路线图](docs/engineering/ROADMAP.md)

## 说明

SlimTrack 以自托管方式运行，适合个人或小团队在本地/私有环境记录和管理健康数据。当前仓库未声明开源许可证；部署到生产环境前请替换所有示例密钥、关闭演示账号、限制数据库与缓存端口，并按实际合规要求处理健康数据。
