# SlimTrack 上云前验收清单（2026-11-16）

> **历史口径说明**：本文是 2026-11-16 的历史验收记录，标题与正文中的"上云前"为当时计划口径；**当前实际只做局域网 demo，云版本尚未执行，未对云端做任何变更、未申请云凭据**。文中业务端口（`11111` / `11131` / `11141`）、旧测试栈 `5434` / `6382` / `8002`、旧容器 `8000` 与当时实测结果均为旧时代原貌，保留不改，请勿照此操作。现行拓扑为 web `12301` / API `12401` / PG `12501` / Redis `12601` / 探针 `12701`，详见 [../PORTS_AND_TRUST_DOMAIN.md](../../engineering/PORTS_AND_TRUST_DOMAIN.md)。

这一页是本次上腾讯云前验收的唯一口径：每条问题、对应证据、以及由谁负责产出。
不是设计文档，是核对表——任何一条拿不出证据，就不算通过。

## 0. 执行位置与不可触碰范围

| 项 | 值 |
|---|---|
| 仓库根 | `C:\ProjectYeb\P1D` |
| 分支 / HEAD | `feature/mcp-slimtrack-1.2` / `8b00903` |
| 业务容器 | `slimtrack-mcp`（宿主 11111 → 容器 8001）、`slimtrack-pg`（11131）、`slimtrack-redis`（11141） |
| 禁止触碰 | `C:\ProjectYeb\P1`（旧版本，8000 端口的旧容器属于它）；同机其余项目容器（p4-agent*、siteyeb*、kb*、eval*） |
| 宿主机 Python | 3.13，只有 fastapi，缺 psycopg/redis → 测试必须在容器内跑 |

## 1. 问题台账与证据归口

| # | 问题（已实测） | 本次处理 | 证据由谁产出 |
|---|---|---|---|
| 1 | 测试写进业务库：`app_users` 583 行、`user_profiles` 834 行（347 行孤儿）、`health_events` 1582 行、`nutrition_logs` 1101 行 | 独立测试栈（pg 5434 / redis 6382 / app 8002）+ run_tests 默认拒绝业务库；业务库按白名单清理 | 测试隔离；数据治理 |
| 2 | `api_v2.register` 复制 demo 档案（`save_profile(user_id, get_profile("default"))`） | 改为发放 `blank_profile()` | 数据治理 |
| 3 | 两套默认档案不一致：`defaults.py` 23 键 / goal 72.0，PG `default` 行 25 键 / goal 68.1 | 定一个权威来源，三处对齐；加断言防漂移 | 数据治理 |
| 4 | 应用容器无 HEALTHCHECK（`docker inspect` = NONE） | Dockerfile 加 HEALTHCHECK，重建后 healthy | 可观测性 |
| 5 | `docs/ENGINEERING_NOTES.md` 已知局限过期（吊销/Redis 限流/审计持久化已实现） | 按实测重写 | 文档一致性 |
| 6 | MCP 零日志：28 个 `@mcp.tool`，目录内 0 次 logger 调用 | 每次调用一行 `mcp_tool=` | 可观测性 |
| 7 | LLM 调用无日志（只有失败 exception 与 httpx 原始行） | `llm_call` 一行：model / tokens / 耗时 / 状态 | 可观测性 |
| 8 | 多 worker 下 RotatingFileHandler 非进程安全 | 进程安全轮转，WEB_CONCURRENCY=3 并发验证 | 可观测性 |
| 9 | 请求日志无 user_id；文本时间戳是容器 UTC 且无时区标识 | `user=` 字段（JWT sub，不验签不记 token）；文本时间带 `+08:00` | 可观测性 |
| 10 | compose 无 logging 段（实跑 Docker 默认 local 驱动），文档写 json-file 10MB×3 | compose 配 json-file 10m×3，`docker inspect` 证明；文档改成实际 | 可观测性 + 文档 |
| 11 | `.github/workflows/ci.yml` 存在但无 remote，从未在真实 runner 跑过 | 不伪造结论，在文档中如实标注 | 文档一致性 |

## 2. 演示数据保留清单（清理时不可误删）

- `user_profiles` 保留：`default`、`demo_xiaoming`、`demo_xiaohong`、`demo_xiaowang` 四行，外加演示脚本用的 `demo_a` / `demo_b` 两个账号及其档案（按 username 解析进清理白名单，不写死 `u_` 开头的随机 id）。
- 场景库来自 `backend/demo_scenarios.py`，`GET /api/v1/demos` 返回 `glp1`、`cgm`、`recomp`、`sleep_stress` 四个场景。
- `scripts/fixtures/demo_users.json` 是三个 demo 档案的种子数据。
- 清理前必须有可读备份：`archive/backups/pre_cleanup_2026-11-16.sql`（`archive/backups/` 已 gitignore）。

## 3. 验收判定（每条都要能贴出命令与输出）

1. 23 套非 LLM 套件 + 3 套真实 LLM 套件全部 PASS，总览行可引用。
2. 业务库只剩保留清单内的行，孤儿档案为 0；备份文件存在、可读、可还原。
3. 新注册账号拿到空白档案：无「陈明」姓名/身高/体重/目标。
4. 每次 MCP 工具调用一行可 grep 日志：工具名、结果、耗时、租户。
5. 应用容器 `docker ps` 显示 `(healthy)`，`docker inspect` 的 `Health.Status` 为 `healthy`。
6. `python run_tests.py` 默认在业务库上会拒绝执行并给出说明。
7. 文档里的工具数 28、套件数、日志驱动、已知局限与实测一致。
8. 演示链路五步走通：首页加载 → 注册/登录 → 聊天拿到模型回复 → 生成健康报告 → 加载一个 demo 场景。
9. 所有改动进 git 新提交，工作区干净；重建镜像后容器内代码与工作区一致。

## 4. 分线归口

| 分线 | 文件域 | 证据文档 |
|---|---|---|
| 测试隔离 | `tests/**`、`run_tests.py`、`docker-compose.test.yml` | `docs/release/2026-11-16-test-isolation.md` |
| 数据治理 | `backend/api_v2.py`、`backend/storage/defaults.py`、`backend/profiles/default.json`、`tests/test_registration_blank.py`、`.gitignore`、`archive/backups/` | `docs/release/2026-11-16-data-and-registration.md` |
| 可观测性 | `Dockerfile`、`docker-compose.yml`、`backend/logging_setup.py`、`backend/request_log.py`、`backend/agent.py`、`backend/mcp_server/**`、`tests/test_mcp_tool_logging.py` | `docs/release/2026-11-16-observability.md` |
| 文档一致性 | `docs/LOGGING.md`、`docs/ENGINEERING_NOTES.md`、`docs/README.md`、`README.md` 等 | 正文即证据 |
| 终局验收 | 只读 + 报告 | 本页第 3 节，逐条命令与输出 |

