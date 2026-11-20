# SlimTrack 1.2

SlimTrack 是健康管理应用。当前形态是”单健康助手 + 结构化健康数据接口 + MCP Server + 睡眠追踪 + 双报告生成 + Demo 场景”的完整闭环，面向减脂管理、饮食运动睡眠建议、用户健康画像沉淀和产品化演示。

## 当前能力

- 体重、目标、BMI、TDEE、推荐摄入和预测曲线联动。
- 支持 kg、公斤、千克、斤等体重单位识别，`2斤 = 1kg`。
- 聊天框可识别“增了两斤”“瘦一斤半”“掉了两斤肉”等体重变化表达。
- 饮食识别加入意图判断，避免把“掉了两斤肉”里的“肉”误记为食物。
- 加入体重常识判断，对极端体重、短期大幅变化和不符合人体情况的数据进行拦截或提醒。
- 初始设置支持推荐占位值、目标体重预测、取消返回、重置确认和全量清空。
- Demo1 展示成功减脂路径，Demo2 展示两个月停滞、评分偏低和执行问题复盘。
- 报告系统支持专属增强报告和普通规则报告；数据少于 7 天时阻止生成并提示继续记录。
- 专属报告支持缓存，当前演示 TTL 为 1 分钟，生产建议改为 12 小时。
- 报告评分结合趋势、BMI、饮水、蛋白、波动和停滞情况，避免停滞场景仍显示高分。
- 饮食、运动和产品建议更贴近中国消费者，同时保留海外代餐/营养产品吸引力。
- 后端提供结构化用户画像、身体状态、习惯偏好和健康事件流接口，便于后续产品复用。
- 当前前端关键动作在后端可用时会自动沉淀为结构化事件，包括档案更新、体重变化、饮食饮水记录、Demo 加载和报告生成。

## 主要文件

```text
SlimTrack.html                  前端单页应用（静态资源，由 web 容器发布）
SlimTrack_files/app.css         拆分后的前端样式
SlimTrack_files/app.js          拆分后的前端应用逻辑
SlimTrack_files/chart.umd.js    本地 Chart.js 兜底依赖
backend/main.py                 FastAPI 后端入口（鉴权与业务；容器内端口 8001）
backend/agent.py                健康助手与报告生成逻辑
backend/user_profiles.py        用户档案业务层（委托存储抽象 + 缓存）
backend/data_store.py           结构化数据接口层（事件/快照，带缓存）
backend/storage/                存储抽象：base / file(迁移用) / postgres
backend/cache/                  L1 TTL+LRU / Redis L2 / singleflight / 启动引导
backend/auth.py                 JWT + PBKDF2 + 身份存储（走存储抽象）
backend/api_v2.py               v2 多租户鉴权 API（面试重点）
backend/security.py             限流 / 安全响应头 / 审计日志
backend/config.py               后端配置（LLM / DB / Redis / 缓存）
backend/mcp_server/             MCP 服务端 v2（resources / tools / prompts 分层）
scripts/migrate_to_pg.py        file(JSON+SQLite) → PostgreSQL 迁移脚本
tests/                          存储/缓存/PG/鉴权/安全/端到端测试
slimtrack_mcp.py                MCP 服务端独立启动入口
docs/PORTS_AND_TRUST_DOMAIN.md  端口表、edge/data 信任域与访问边界
start_backend.bat               一键启动后端脚本
start_mcp.bat                   一键启动 MCP 服务端脚本
docs/                           工作日志和文档索引
release_1_2.md                  最新发布记录
improvements.md                 下一阶段产品改进方向
encoding_incident.md             编码事故记录和安全编辑规范
```

## 本地启动

推荐用 Docker Compose，一条命令起全栈（web + API + PostgreSQL + Redis + 监控探针）：

```bash
docker compose up -d --build
```

从前端入口打开 UI（同源，由 web 容器转发到 API）。本机用 `127.0.0.1`，局域网内用宿主局域网 IP：

```text
http://<局域网IP>:12301/
```

API 也可在其发布的宿主端口上独立直连，便于调试：

```text
http://<局域网IP>:12401/
```

首次启动后如需演示数据，把历史 JSON/sqlite 数据灌入 PG（PG `12501`，本机/局域网可达，强口令）：

```bash
DATABASE_ADMIN_URL="postgresql://slimtrack:<POSTGRES_PASSWORD>@localhost:12501/slimtrack" \
DATABASE_URL="postgresql://slimtrack_app:<APP_DB_PASSWORD>@localhost:12501/slimtrack" \
python scripts/migrate_to_pg.py
```

也可以单独跑 API（需先有可用的 PG 与 Redis，配置见 `backend/.env.example`）：

```powershell
python -m uvicorn backend.main:app --host 0.0.0.0 --port 12401
```

> 注：Compose 下 API 进程容器内监听 `8001`，变的只是宿主映射；前端静态页由 web 容器发布并同源转发到 API，后端不再以单端口合体方式托管页面。默认后端已是 PostgreSQL，不再使用 SQLite 存业务数据；`backend/storage/file_store.py` 仅保留给迁移脚本读取历史数据。

### 端口分配（P1，业务栈，局域网 demo）

端口按冻结拓扑分配；容器内端口保持标准值。demo 授权下五个宿主端口全部发布到 `0.0.0.0`，本机与局域网可达。

| 服务 | 容器名 | 宿主端口 | 容器内端口 | 绑定 / 暴露范围 |
|---|---|---|---|---|
| 前端 web（nginx 静态入口 + 同源转发） | `slimtrack-web` | 12301 | 80 | `0.0.0.0`，edge，本机/局域网 UI 入口 |
| API（FastAPI） | `slimtrack-mcp`（名字保留） | 12401 | 8001 | `0.0.0.0`，edge，可独立直连；仍需凭据 |
| PostgreSQL | `slimtrack-pg` | 12501 | 5432 | `0.0.0.0`，data 网络；强口令保护 |
| Redis | `slimtrack-redis` | 12601 | 6379 | `0.0.0.0`，data 网络；`requirepass` 密码保护 |
| 监控只读探针 | `slimtrack-monitor` | 12701 | 80 | `0.0.0.0`，edge；只 GET/HEAD，不转发管理写接口 |

隔离测试栈（不占生产端口，尾号 91）：

| 服务 | 宿主端口 | 容器内端口 |
|---|---|---|
| 测试 web | 12391 | 80 |
| 测试应用 | 12491 | 8001 |
| 测试 PostgreSQL | 12591 | 5432 |
| 测试 Redis | 12691 | 6379 |

### 信任域分层

- `edge` 网络：`slimtrack-web`、`slimtrack-mcp`、`slimtrack-monitor`，是入口层。
- `data` 网络：`slimtrack-mcp`、`slimtrack-pg`、`slimtrack-redis`。当前 Docker Desktop demo 使用隔离私有网桥、**未设置 `internal: true`**，因为该环境下 internal 网络不会发布宿主端口，而 demo 需要 `12501` / `12601` 可达；生产 / 云版本恢复 internal 并停止发布数据库、缓存、探针端口。
- 本局域网 demo 有意放开网络边界，访问控制下沉到应用层与凭据层，而不是靠藏端口：
  - web 只提供静态入口与同源转发；API 在应用层做 JWT / admin token 鉴权，`12401` 直连也必须带凭据才能读写业务数据。
  - PostgreSQL 使用强口令（superuser 与应用角色分别强口令），无口令连接被拒绝。
  - Redis 启用 `requirepass` 密码认证，无密码访问被 `NOAUTH` 拒绝。
  - 监控探针只读（`/health`、`/ready`、`/metrics`，仅 `GET/HEAD`），不转发管理写接口。
- **五端口全开放仅用于本机 / 局域网 demo，不要用于生产。** 生产（或未来云版本）必须把数据层收回私有网络，停止发布数据端口与探针端口，只暴露前端入口。

完整五端口表、信任域分层图、越权访问预期结果与最小验证命令：[docs/PORTS_AND_TRUST_DOMAIN.md](docs/PORTS_AND_TRUST_DOMAIN.md)。

如需 MCP 集成（Claude Desktop / Codex），还需运行：

```text
start_mcp.bat
```

## 多用户与登录

首页导航右侧有「登录」入口：

- **登录/注册后**：所有记录的 `user_id` 来自 JWT，切换账号看到的体重、饮食、睡眠互不影响；聊天改走 `/api/v2/chat`，身份只能从 token 派生，客户端伪造 `user_id` 会被忽略。
- **未登录时**：沿用演示账号 `default`，功能与之前完全一致，方便直接体验。
- **边界**：除聊天外的数据接口仍是 v1（兼容旧前端），但 `user_id` 已按账号隔离；完整的鉴权与行级安全在 v2 与 `/interview` 演示页。

## 存储与缓存

| 层 | 实现 | 说明 |
|----|------|------|
| 主存储 | PostgreSQL 16 | `user_profiles` / `health_events` / `app_users`，JSONB + GIN 索引 |
| 租户隔离 | 行级安全 RLS | 应用用非超管角色连接，`FORCE ROW LEVEL SECURITY` 兜底 |
| L1 缓存 | 进程内 TTL + LRU | 零依赖，命中率/淘汰数可观测 |
| L2 缓存 | Redis | 跨副本共享，`allkeys-lru` 淘汰 |
| 防击穿 | singleflight | 同 key 并发 miss 只回源一次 |
| 限流 | Redis 滑动窗口 | ZSET 实现，多副本配额一致 |
| 登出 | Token 黑名单 | TTL = 剩余有效期，自动清理 |

可观测端点：

```text
GET /health            liveness（进程存活，不查依赖）
GET /ready             readiness（检查 PG / Redis，报告 rls_enforced）
GET /api/v2/cache/stats 缓存命中率、合并次数、L2 key 数（需 Bearer token）
POST /api/v2/cache/warmup 预热当前租户热点 key
```

切换/降级行为：Redis 不可用时自动降级为 L1-only + 进程内限流，接口仍可用。

## 文档

- [English README](README.md)
- [端口与信任域说明](docs/PORTS_AND_TRUST_DOMAIN.md)
- [文档索引](docs/README.md)
- [1.2 发布记录](release_1_2.md)
- [数据库与缓存改造：决策、踩坑与面试清单](docs/DB_AND_CACHE_LEARNING.md)
- [全链路审计报告：发现的问题与修复验证](docs/AUDIT_AND_FIXES.md)
- [未来云版本方案（尚未执行）](docs/DEPLOY_TENCENT_CLOUD.md)
- [MCP 工具参考](docs/mcp-tools.md)
- [下一阶段改进方向](improvements.md)
- [编码事故记录](encoding_incident.md)
- [聊天日志](docs/chat_log_2026-05-04.md)

## 产品判断

当前不急着拆多智能体。更优先的是把“用户健康画像 + 事件流 + 状态投影”做稳。后续要做 App、小程序、教练端、CRM、智能周报、RAG 知识库或多智能体，都可以复用这层数据底座。

## 工程化说明

前端已经从原来的巨大单文件 HTML 拆成较小的 HTML 壳，以及外部 `app.css` 和 `app.js`。页面结构和视觉不变，但后续编辑样式或业务逻辑时不再需要重写整份 HTML，可以降低编码损坏风险。

`slimtrack-web` 容器（nginx）发布前端静态页面，并把同源相对路径请求转发到 `slimtrack-mcp` API 容器。前端接口调用全用相对路径，从 `12301` 同源即可跑通；不需要改页面，也不需要配置 CORS。

## 内容边界

饮食、运动和产品推荐仅作为健康管理建议，不替代医生或营养师意见。代餐、补剂和食品推荐按“场景适配、替代一餐、补足缺口”表达，避免承诺治疗、快速减重或直接燃脂效果。
