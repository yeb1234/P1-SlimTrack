# SlimTrack 文档地图

> 当前版本、在办事项和最近验证看 [PROJECT_STATUS](../PROJECT_STATUS.md)；产品概览和启动方式看 [根 README](../README.md)。
> 本页按**用途**分类，不按文件新旧。一个文档放一个主分类，需要时只做交叉链接。

## 四类文档

| 类别 | 回答的问题 | 维护方式 |
|---|---|---|
| [功能与实现](#功能与实现) | 现在的系统怎么工作、怎么部署、接口是什么 | 跟代码同步；行为变了就改 |
| [测试与评估](#测试与评估) | 当时测了什么、结果如何、证据在哪 | 带日期追加；不回写旧数字 |
| [长周期记录](#长周期记录) | 哪个版本、哪次交付发生了什么 | 只追加；保留历史原貌 |
| [坑点与复盘](#坑点与复盘) | 踩过什么坑、根因是什么、怎么防回归 | 一事一条；链到证据 |

目录对应：`engineering/`、`qa/`、`releases/`、`retrospectives/`；`assets/`、`deploy/` 是非文档资产。

### 快速阅读路径

- **5 分钟了解项目**：根 [README](../README.md) → [ARCHITECTURE](engineering/ARCHITECTURE.md) → [mcp-tools](engineering/mcp-tools.md)
- **面试 / 评审**：[ARCHITECTURE](engineering/ARCHITECTURE.md) → [MULTI_TENANT](engineering/MULTI_TENANT.md) → [AUDIT_AND_FIXES](qa/AUDIT_AND_FIXES.md) → [PITFALLS](retrospectives/PITFALLS.md)
- **接手运行**：[PORTS_AND_TRUST_DOMAIN](engineering/PORTS_AND_TRUST_DOMAIN.md) → [LOGGING](engineering/LOGGING.md) / [OBSERVABILITY](engineering/OBSERVABILITY.md) → [SHARED_DB_CUTOVER](engineering/SHARED_DB_CUTOVER.md) → [部署教程](deploy/SlimTrack-IP演示部署教程.html)
- **做复盘**：[PITFALLS](retrospectives/PITFALLS.md) → [发布记录](releases/) → [PROJECT_STATUS](../PROJECT_STATUS.md)

## 功能与实现

描述**当前行为**的文档。改动对应模块时，这些文档要和代码一起改；与代码冲突时，以代码和测试为准。

| 文档 | 内容 | 时效 |
|---|---|---|
| [架构说明](engineering/ARCHITECTURE.md) | 组件边界、请求链路、数据模型、缓存与部署形态 | 现行 |
| [MCP Server 设计](engineering/mcp-tools.md) | 业务问题到数据映射，28 个工具 / 7 个资源（1 静态 + 6 URI 模板）/ 4 Prompt | 现行 |
| [多租户与权限](engineering/MULTI_TENANT.md) | JWT、身份派生、RLS、租户配额和两阶段删除 | 现行 |
| [数据库与缓存](engineering/DATABASE_AND_CACHE.md) | PG/JSONB 选型、RLS、L1/L2 缓存、并发与迁移复盘 | 现行（含迁移史） |
| [数据库迁移](engineering/MIGRATIONS.md) | Alembic 版本、启动检查和迁移操作 | 现行 |
| [日志](engineering/LOGGING.md) | 结构化日志、`request_id`、轮转和常用排查命令 | 现行 |
| [Langfuse v4 可观测](engineering/OBSERVABILITY.md) | chat / report / web_search 的 trace、generation、token 与降级 | 现行 |
| [敏感问题 HITL](engineering/HITL.md) | 敏感健康问题的确定性反问、pending 状态与接口字段 | 现行 |
| [设备接入接口](engineering/DEVICE_API.md) | 电子秤、手环等设备上传契约、幂等与认证边界 | 现行 |
| [端口与信任域](engineering/PORTS_AND_TRUST_DOMAIN.md) | 宿主端口、容器网络、访问边界 | 现行 |
| [共享 PG / Redis 切换](engineering/SHARED_DB_CUTOVER.md) | 同机共享数据层的切换、迁移与回滚 runbook | 现行 |
| [版本与发布规则](engineering/VERSIONING.md) | SemVer 判定、版本来源、发布流程与 tag 约定 | 现行 |
| [内容与提示词版本](../content/README.md) | `content_versions`、发布/回滚与运行时回退 | 现行 |
| [IP 演示部署教程](deploy/SlimTrack-IP演示部署教程.html) | 本机 / CVM 的部署步骤、端口和排障 | 现行 |
| [路线图](engineering/ROADMAP.md) | 下一阶段产品与工程方向 | 规划 |
| [云版本方案](engineering/DEPLOY_TENCENT_CLOUD.md) | 腾讯云部署设想 | 未执行 |
| [未来工具方向](engineering/FUTURE_TOOLS.md) | 尚未落地的工具与集成设想 | 设想 |

## 测试与评估

回答“当时测了什么、结果如何”。这里的数字是**带日期的快照**，不要直接当成当前版本的性能或覆盖率；当前回归入口是 `run_tests.py`。

| 文档 / 入口 | 内容 | 时效 |
|---|---|---|
| [性能与容量](qa/PERFORMANCE.md) | 本机压测口径、延迟、并发与容量边界 | 单机实测快照 |
| [1.2 全链路审计 + 1.3 复核](qa/AUDIT_AND_FIXES.md) | 1.2 现场审计、12 + 8 个问题及修复证据；文末追加 1.3.0 复核与当前回归 | 2026-11-15 历史 + 2026-12-01 复核 |
| [上云前验收清单](releases/2026-11-16/2026-11-16-acceptance-checklist.md) | 2026-11-16 交付线的验收项与证据要求 | 历史；云未执行 |
| [测试隔离线验收](releases/2026-11-16/2026-11-16-test-isolation.md) | 独立测试栈、端口隔离、夹具和清理证据 | 2026-11-16 历史 |
| [1.2 健康聊天评估](../backend/eval/health_chat/P1D健康聊天评估报告.html) | 25 个独立租户的真实 `/chat` 评估、原始结果与复现脚本 | 1.2 历史 |
| [`run_tests.py`](../run_tests.py) + [`docker-compose.test.yml`](../deploy/compose/docker-compose.test.yml) | 当前非 LLM / 真实 LLM 回归入口，测试栈在 `12491` | 现行 |
| [`backend/tests/`](../backend/tests/) | 存储、RLS、缓存、并发、多租户、MCP、端到端与请求边界测试 | 现行 |

## 长周期记录

按时间追加，保留当时路径、端口和测试数字。历史记录不改写成“现在时”；最新状态看 [PROJECT_STATUS](../PROJECT_STATUS.md)。

| 时间 | 文档 | 内容 |
|---|---|---|
| 2026-05-04 | [1.0](releases/v1.0.md) / [1.1](releases/v1.1.md) | 早期本地版：文件/SQLite、`8000` 端口 |
| 2026-06-03 | [1.2](releases/v1.2.md)、[MCP 配置与测试记录](releases/2026-06-03-mcp-codex-claude-setup.md) | 单端口合体时代、Claude Desktop / Codex 接入 |
| 2026-11-16 | [交付线索引](releases/2026-11-16/README.md)、[数据治理](releases/2026-11-16/2026-11-16-data-and-registration.md)、[可观测性](releases/2026-11-16/2026-11-16-observability.md) | 上云前四条交付线的原始记录；验收与测试两条见上一节 |
| 2026-12-01 | [1.3.0](releases/v1.3.md)、[CHANGELOG](../CHANGELOG.md) | HITL、内容版本化、后端分层、Langfuse v4、目录收紧 |
| 滚动更新 | [PROJECT_STATUS](../PROJECT_STATUS.md) | 当前版本、在办事项、最近验证；状态页，不是历史归档 |

## 坑点与复盘

把“踩过的坑”从审计、事故和设计复盘中提炼出来，按根因归类。新坑先补 [PITFALLS](retrospectives/PITFALLS.md)，再链到原始证据；不要只写一句“注意一下”。

| 文档 | 内容 |
|---|---|
| [PITFALLS](retrospectives/PITFALLS.md) | 跨版本坑点索引：并发丢数据、RLS 绕过、LLM 空回复、缓存串号、编码损坏、测试启动竞态、文档漂移 |
| [编码事故记录](retrospectives/ENCODING_INCIDENT.md) | 中文 HTML 整文件重写导致编码损坏的完整事故与安全编辑规则 |
| [工程演进与设计复盘](retrospectives/ENGINEERING_NOTES.md) | 1.1 → 1.3.0 的工程改进、关键设计问题、已知局限和后续优先级 |

具体证据主要在 [AUDIT_AND_FIXES](qa/AUDIT_AND_FIXES.md)（测试与评估）和 [DATABASE_AND_CACHE](engineering/DATABASE_AND_CACHE.md)（功能与实现）里；`PITFALLS` 按条目直接链过去，不重复抄全文。

## 维护规则

1. **功能文档**只写当前行为；行为变更时同一个提交里更新，不把历史口径混进来。
2. **测试 / 评估**按次记录，文件名或正文带日期；旧数字保留，新结论另起一节或新文件。
3. **长周期记录**只追加，不改写当时的端口、路径和结果；需要说明变化时加“历史口径说明”横幅。
4. **坑点**必须写清：现象、根因、修法、防回归；能链到测试或事故记录就链。
5. 新增文档后，回到本页加一行；没有归类的文档，视为还没写完。
6. 已按四类分目录：`engineering/`、`qa/`、`releases/`、`retrospectives/`；新增文档直接放对应目录，回到本页加一行，跨目录链接一律用相对路径。原来的 `release/` 已并入 `releases/2026-11-16/`，不再保留同义目录。

## 当前运行状态

- `slimtrack-web`（Nginx）发布静态页面并同源转发 API；默认对局域网开放 `12301`。
- `slimtrack-mcp`（FastAPI）负责鉴权、健康数据、助手、报告、MCP 工具和审计；默认只绑本机 `12401`。
- PostgreSQL 与 Redis 默认只绑本机 `12501` / `12601`，由强口令和 `requirepass` 保护。
- `slimtrack-monitor` 只读转发 `/health`、`/ready`、`/metrics`，默认只绑本机 `12701`。
- 本机镜像可选携带 `demo/demo.html` 与 `interview/index.html`，分别由 `/demo.html`、`/interview` 提供；干净 checkout 缺失时返回 404，不影响产品主链路。
- Langfuse v4 作为旁路可观测接入 chat / report / web_search；没有 key 或实例不可达时自动 no-op。
- v1 / v2 账号路由都从 Bearer JWT 派生身份；生产默认 `V1_AUTH_MODE=jwt`，隔离测试栈才允许为旧夹具设 `legacy`。v2 启用数据库行级安全；MCP 以独立 stdio 进程对外提供工具。
- 同机已有共享底座时，可用 `deploy/compose/docker-compose.shared.yml` 接入 `db_p1` / Redis DB 0，原自带数据层保留可回滚。
- Windows 本机双击根目录 `start_all.bat`，会启动 Docker Desktop、拉起前后端并打开 `12301`。

```bash
docker compose up -d --build                                      # Web + API + PG + Redis + Monitor
docker compose -f deploy/compose/docker-compose.test.yml up -d --build
docker compose -f deploy/compose/docker-compose.test.yml exec test-app python run_tests.py       # 非 LLM 回归（测试栈 12491）
docker compose -f deploy/compose/docker-compose.test.yml exec test-app python run_tests.py --llm # 追加真实 LLM 用例
```

依赖装在应用镜像里。宿主机没有虚拟环境时直接运行 `python run_tests.py` 可能因缺少 `psycopg` / `redis` 在环境检查阶段退出，不是产品逻辑错误。

## 非文档资产

- `assets/`：架构图、品牌标识和页面截图。
- `deploy/_preview/`：部署教程的桌面 / 移动端预览图。
- `qa/`：性能、审计与验收入口，以及页面验收截图；截图不是测试结论本身。
