# SlimTrack 文档索引

## 项目与架构

| 文档 | 内容 |
|---|---|
| [项目主页](../README.md) | 产品概览、功能、快速开始、端口与目录结构 |
| [English README](../README_EN.md) | English overview and quick start |
| [架构说明](ARCHITECTURE.md) | 组件边界、请求链路、数据模型、缓存与部署形态 |
| [工程演进与设计复盘](ENGINEERING_NOTES.md) | 1.1 → 1.3 的改进、关键设计问题、已知局限和后续优先级 |
| [1.2 全链路审计报告](AUDIT_AND_FIXES.md) | 1.2 现场的真实问题、证据与修复；文首注明后续变化 |

## 数据与运行时

| 文档 | 内容 |
|---|---|
| [数据库与缓存](DATABASE_AND_CACHE.md) | 存储选型、JSONB、RLS、L1/L2 缓存、并发问题和迁移过程 |
| [数据库迁移](MIGRATIONS.md) | Alembic 版本、启动检查和迁移操作 |
| [多租户与权限](MULTI_TENANT.md) | JWT、身份派生、租户隔离和 RLS |
| [性能与容量](PERFORMANCE.md) | 压测口径、延迟、并发和容量边界 |
| [日志与排障](LOGGING.md) | 结构化日志、请求 ID、日志轮转和常用排查命令 |
| [Langfuse v4 可观测](OBSERVABILITY.md) | chat / report / web_search 的 trace、generation、token 与降级 |
| [共享 PG / Redis 切换](SHARED_DB_CUTOVER.md) | 同机共享数据层：口令对齐、切换、数据迁移与回滚 |
| [端口与信任域](PORTS_AND_TRUST_DOMAIN.md) | 宿主端口、容器网络和信任边界 |
| [内容与提示词版本](../content/README.md) | `content_versions`、发布/回滚与运行时回退 |

## 接口与集成

| 文档 | 内容 |
|---|---|
| [MCP Server 设计](mcp-tools.md) | 业务问题到数据映射、工具 / 资源 / Prompt 清单 |
| [敏感问题 HITL](HITL.md) | 敏感健康问题的确定性反问、pending 状态与接口字段 |
| [设备接入接口](DEVICE_API.md) | 电子秤、手环等设备上传契约、幂等与认证边界 |
| [MCP 配置与测试记录（历史）](2026-06-03-mcp-codex-claude-setup.md) | Claude Desktop / Codex 的本地接入记录；路径已校正，工具数按当时记录 |
| [未来工具方向](FUTURE_TOOLS.md) | 尚未落地的工具与集成设想 |

## 发布与路线

| 文档 | 内容 |
|---|---|
| [1.0 发布记录](releases/v1.0.md) | 初始版本范围与验证 |
| [1.1 发布记录](releases/v1.1.md) | 数据接口、MCP 与前端整理 |
| [1.2 发布记录](releases/v1.2.md) | 多租户、PostgreSQL、Redis、网关与安全收口 |
| [1.3.0 发布记录](releases/v1.3.md) | HITL、内容版本化、后端分层与交付结构 |
| [版本与发布规则](VERSIONING.md) | SemVer 判定、版本来源、发布流程与 tag 约定 |
| [历史健康聊天评估（1.2）](../backend/eval/health_chat/P1D健康聊天评估报告.html) | 25 个独立租户的真实 `/chat` 评估、原始结果与复现脚本 |
| [路线图](ROADMAP.md) | 下一阶段产品与工程方向 |
| [编码事故记录](ENCODING_INCIDENT.md) | 中文 HTML 整文件重写的风险与安全编辑规则 |

## 当前运行状态

- `slimtrack-web`（Nginx）发布静态页面并同源转发 API；默认对局域网开放 `12301`。
- `slimtrack-mcp`（FastAPI）负责鉴权、健康数据、助手、报告、MCP 工具和审计；默认只绑本机 `12401`。
- PostgreSQL 与 Redis 默认只绑本机 `12501` / `12601`，由强口令和 `requirepass` 保护。
- `slimtrack-monitor` 只读转发 `/health`、`/ready`、`/metrics`，默认只绑本机 `12701`。
- 本机镜像可选携带 `demo/demo.html` 与 `interview/index.html`，分别由 `/demo.html`、`/interview` 提供；干净 checkout 缺失时返回 404，不影响产品主链路。
- Langfuse v4 作为旁路可观测接入 chat / report / web_search；没有 key 或实例不可达时自动 no-op。
- v1 / v2 账号路由都从 Bearer JWT 派生身份，v2 启用数据库行级安全；MCP 以独立 stdio 进程对外提供工具。
- 同机已有共享底座时，可用 `deploy/compose/docker-compose.shared.yml` 接入 `db_p1` / Redis DB 0，原自带数据层保留可回滚。
- Windows 本机双击根目录 `start_all.bat`，会启动 Docker Desktop、拉起前后端并打开 `12301`。

```bash
docker compose up -d --build                          # Web + API + PG + Redis + Monitor
docker exec slimtrack-mcp python run_tests.py         # 非 LLM 回归
docker exec slimtrack-mcp python run_tests.py --llm   # 追加真实 LLM 用例
```

依赖装在应用镜像里。宿主机没有虚拟环境时直接运行 `python run_tests.py` 可能因缺少 `psycopg` / `redis` 在环境检查阶段退出，不是产品逻辑错误。
