# 测试隔离线验收证据（2026-11-16）

> **历史口径说明**：本文是 2026-11-16 的历史验收记录，文中业务端口（`11111` / `11131` / `11141`）、测试栈端口（`11121` / `11171` / `11181`）、旧内部映射（`5433` / `6381` / `6382` / `8002` / `8003`）、容器内 `8001` 及当时实测结果均为旧时代原貌，保留不改，请勿照此操作。现行业务拓扑为 web `12301` / API `12401` / PG `12501` / Redis `12601` / 探针 `12701`；隔离测试栈尾号 91 为 `12391` / `12491` / `12591` / `12691`，详见 [../PORTS_AND_TRUST_DOMAIN.md](../../engineering/PORTS_AND_TRUST_DOMAIN.md)。

分线：测试隔离。范围 `tests/**`、`run_tests.py`、`docker-compose.test.yml`、测试夹具与播种脚本。
不触碰：档案生成逻辑、日志实现、文档正文；业务栈容器与业务库；其他 19 个项目容器。

- 仓库根：`C:\ProjectYeb\P1D`
- 分支 / HEAD：`feature/mcp-slimtrack-1.2` / `8b00903`
- 执行位置：Windows 宿主机，测试一律在 `slimtrack-test-app` 容器内执行（宿主机 Python 3.13 缺 psycopg/redis，无法直跑）。

> 端口迁移说明：2026-11-16 起业务栈宿主端口改为 11111/11131/11141，测试栈改为 11121/11171/11181；本文下方命令与输出是迁移前实跑记录，保留原值。

## 1. 隔离测试栈结构与端口

`docker-compose.test.yml` 三服务，全部独立于业务栈，不共用卷名、端口、网络别名。

| 服务（compose 名） | 容器名 | 宿主机端口 → 容器端口 | 业务对照 | 说明 |
|---|---|---|---|---|
| `test-pg` | `slimtrack-test-pg` | `11171:5432` | 业务 `slimtrack-pg` `11131` | 独立 named volume `slimtrack_test_pgdata`（实际卷名 `p1d_slimtrack_test_pgdata`）；`pg_isready` healthcheck |
| `test-redis` | `slimtrack-test-redis` | `11181:6379` | 业务 `slimtrack-redis` `11141` | `redis-cli ping` healthcheck；256mb LRU |
| `test-app` | `slimtrack-test-app` | `11121:8001` | 业务 `slimtrack-mcp` `11111` | `build: .` 复用根 Dockerfile；`depends_on` 两个健康检查通过后才启动 |

测试应用内部连接（容器网络别名，不经宿主机端口）：

- `DATABASE_URL=postgresql://slimtrack_app:slimtrack_app_pw@test-pg:5432/slimtrack`
- `DATABASE_ADMIN_URL=postgresql://slimtrack:slimtrack@test-pg:5432/slimtrack`
- `REDIS_URL=redis://test-redis:6379/0`
- `STORAGE_BACKEND=postgres`，`LOG_FILE=/app/logs/app.log`，日志挂载 `./logs/test:/app/logs`
- `LLM_API_KEY / LLM_BASE_URL / LLM_MODEL / ENABLE_THINKING / REASONING_EFFORT / JWT_SECRET / ADMIN_TOKEN` 从宿主机 `.env` 透传（缺省值兜底）
- 注入 `SLIMTRACK_TEST_STACK=1`：标记当前进程在隔离测试栈内，供护栏识别「容器内 127.0.0.1:8001 是本地测试进程，不是宿主机发布的业务实例」。

业务卷未被测试栈声明：`p1d_slimtrack_mcp_auth/events/nutrition/pgdata/profiles/sleep`、`p1_slimtrack_events/nutrition/profiles` 在 `down -v` 后逐一核对仍在。

## 2. 连接点改造（去硬编码）

后端地址统一读环境变量 `SLIMTRACK_BASE_URL`，默认值保留 `http://127.0.0.1:8001`（容器内自测正好命中本地测试进程，原有可用性不变）。

- 直接 `os.getenv("SLIMTRACK_BASE_URL", 默认)`：`test_admin.py`、`test_e2e_container.py`、`test_disclaimer.py`、`test_llm_live.py`、`test_frontend_auth_flow.py`、`test_multi_tenant.py`、`test_performance.py`、`test_scenarios.py`、`test_topic_scope.py`、`test_weather.py`。
- argv 兜底（`argv[1]` > `SLIMTRACK_BASE_URL` > 默认）：`probe_endpoints.py`、`test_concurrency.py`。
- `test_logging.py`：删除原先 `os.environ.setdefault` 钉死 `127.0.0.1:5433` 业务库的两条；数据库连接由 `run_tests.py` 子进程环境注入。
- `test_migrations.py`：DSN 改读 `DATABASE_ADMIN_URL`，未设置时 SKIP 退出 0。
- `test_multi_tenant.py`：Redis 连接改读 `REDIS_URL`，不再硬编码业务 `6381`。

`run_tests.py` 子进程环境显式注入 `SLIMTRACK_BASE_URL / DATABASE_URL / DATABASE_ADMIN_URL / REDIS_URL`，避免套件回落到本机默认地址。

## 3. 安全护栏（默认拒绝业务库 / 业务实例）

### 3.1 判定规则

- 业务签名常量：PG 端口 `{11131}`、Redis 端口 `{11141}`、应用端口 `{8001, 11111}`（容器内 8001 + 宿主发布 11111）；本地宿主集合 `{127.0.0.1, localhost, ::1, 0.0.0.0}`。
- `DATABASE_URL` / `DATABASE_ADMIN_URL` 命中 11131、`REDIS_URL` 命中 11141、或未带 `SLIMTRACK_TEST_STACK=1` 时本地 8001/11111 被视为业务实例 → 中止。
- 退出码：护栏中止 `3`；依赖未就绪 `2`；套件失败 `1`；无匹配套件 `1`。
- 新增参数：`--base-url`、`--allow-business`。`--allow-business` 仅打印显式警告后放行，不跳过后续依赖检查。

### 3.2 实测记录（本轮在测试栈容器内复采）

**拒绝 A —— 指向业务实例（本地 8001），退出码 3**

命令（清空测试栈标记与数据库环境变量，回落默认 8001）：

```
docker exec -e SLIMTRACK_TEST_STACK= -e DATABASE_URL= -e DATABASE_ADMIN_URL= -e REDIS_URL= slimtrack-test-app python run_tests.py
```

输出原文：

```
检测到业务库/业务实例，已中止；确认要跑请加 --allow-business
  ✗ BASE_URL 指向业务实例（http://127.0.0.1:8001）
EXIT=3
```

**拒绝 B —— 指向业务库 / 业务 Redis，退出码 3**

命令（DB/Redis 指 5433/6381，`--base-url` 指 8002）：

```
docker exec -e DATABASE_URL=postgresql://slimtrack:slimtrack@127.0.0.1:5433/slimtrack \
  -e DATABASE_ADMIN_URL=postgresql://slimtrack:slimtrack@127.0.0.1:5433/slimtrack \
  -e REDIS_URL=redis://127.0.0.1:6381/0 \
  slimtrack-test-app python run_tests.py --base-url http://127.0.0.1:8002
```

输出原文：

```
检测到业务库/业务实例，已中止；确认要跑请加 --allow-business
  ✗ DATABASE_URL 指向业务库（127.0.0.1:5433/slimtrack）
  ✗ DATABASE_ADMIN_URL 指向业务库（127.0.0.1:5433/slimtrack）
  ✗ REDIS_URL 指向业务 Redis（127.0.0.1:6381）
EXIT=3
```

**放行记录 —— `--allow-business` 显式豁免，退出码 1（无匹配套件）**

```
docker exec -e DATABASE_URL=postgresql://slimtrack:slimtrack@127.0.0.1:5433/slimtrack \
  -e DATABASE_ADMIN_URL=postgresql://slimtrack:slimtrack@127.0.0.1:5433/slimtrack \
  -e REDIS_URL=redis://127.0.0.1:6381/0 \
  slimtrack-test-app python run_tests.py --allow-business --base-url http://127.0.0.1:8002 --only zzz-no-match
```

输出原文：

```
⚠ --allow-business：已显式放行以下业务目标：
  ! DATABASE_URL 指向业务库（127.0.0.1:5433/slimtrack）
  ! DATABASE_ADMIN_URL 指向业务库（127.0.0.1:5433/slimtrack）
  ! REDIS_URL 指向业务 Redis（127.0.0.1:6381）
没有匹配的测试套件
EXIT=1
```

说明：护栏在套件选择之前拦截；`--allow-business` 仅豁免护栏判定，未跳过依赖检查。

## 4. 非 LLM 套件实测结果（干净重建后终轮）

复现前提：`down -v` 删除测试卷 → `up -d --build` 全新构建 → 播种演示夹具 → 全量跑测。

总览行原文：

```
结果：21 通过 / 2 失败，共 23 套，耗时 25.9s
```

| # | 套件 | 文件 | 结果 | 耗时 |
|---|---|---|---|---|
| 1 | 存储抽象与 L1 缓存 | `tests/test_storage_cache.py` | PASS | 0.8s |
| 2 | PostgreSQL 与 RLS | `tests/test_postgres.py` | PASS | 1.3s |
| 3 | Redis 三角色 | `tests/test_redis_cache.py` | PASS | 0.4s |
| 4 | 数据完整性 | `tests/test_data_integrity.py` | PASS | 3.9s |
| 5 | 对话日志 | `tests/test_conversation.py` | PASS | 1.0s |
| 6 | 场景库 | `tests/test_scenarios.py` | PASS | 2.3s |
| 7 | 天气与户外适宜度 | `tests/test_weather.py` | PASS | 0.2s |
| 8 | 食物与运动参考数据 | `tests/test_reference_data.py` | PASS | 0.7s |
| 9 | 免责声明 | `tests/test_disclaimer.py` | PASS | 0.6s |
| 10 | 性能与稳定性 | `tests/test_performance.py` | PASS | 0.2s |
| 11 | 多租户隔离与配额 | `tests/test_multi_tenant.py` | PASS | 1.2s |
| 12 | 管理端租户操作 | `tests/test_admin.py` | PASS | 0.4s |
| 13 | 数据库迁移状态 | `tests/test_migrations.py` | PASS | 0.5s |
| 14 | 请求日志 | `tests/test_logging.py` | PASS | 1.4s |
| 15 | v2 鉴权隔离 | `tests/test_v2_auth.py` | PASS | 2.5s |
| 16 | 安全中间件 | `tests/test_security.py` | PASS | 3.0s |
| 17 | 容器端到端 | `tests/test_e2e_container.py` | PASS | 0.3s |
| 18 | MCP v2 结构与行为 | `tests/test_mcp_tools.py` | PASS | 1.2s |
| 19 | MCP stdio 协议 | `tests/test_mcp_stdio.py` | PASS | 1.1s |
| 20 | 全端点探测 | `tests/probe_endpoints.py` | PASS | 0.6s |
| 21 | 并发写入 | `tests/test_concurrency.py` | PASS | 0.6s |
| 22 | 注册空白档案 | `tests/test_registration_blank.py` | 首轮 FAIL（已解决，见 §4.3、§6.1） | 0.4s |
| 23 | MCP 工具调用日志 | `tests/test_mcp_tool_logging.py` | 首轮 FAIL（run5 已 PASS，见 §4.3、§6.2） | 1.4s |

原有 21 套非 LLM 套件全部 PASS；未放宽任何断言、未删除套件、未把失败记为「已知问题」凑绿。本表为 run3 快照，最新全量结果以 §4.3 run5 为准。

### 4.1 排查与根因修复脉络

- **演示档案/事件缺失**：`reference_data`、`e2e_container` 首轮因测试库无演示 persona 与历史事件失败。从业务库只读导出 7 个规范演示档案的 profiles + 261 条 events 到 `tests/fixtures/demo_fixture.json`，由 `scripts/seed_test_demo.py` 幂等播种（管理员 DSN 先清这些 user_id 历史行，再走 `save_profile` + `append_events_batch` 写回测试库）；播种时事件日期按当天回溯重排（见 §4.2、§6.3）。旧 `seed_demo.py` 已滞后于 SQLModel 存储重写（导入 `EVENTS_DIR/event_path` 失败），未复用。
- **限流 429**：套件间共享注册配额；`reset_rate_limits()` 在每套开跑前清 `slimtrack:rl:*` 计数器，缓存数据不动。
- **MCP 日志包装层 `KeyError: "Attempt to overwrite 'args' in LogRecord"`**：工具调用本身成功（HTTP 200），崩溃发生在日志包装层。本地工作盘 `backend/mcp_server/tool_logging.py` 已是修复版 `arg_summary`（保留名 `args` 不能进 `extra`），应用镜像层为过期旧版 `"args": args_summary`；`up -d --build` 重建镜像使镜像与磁盘同步后，MCP v2、stdio 两套转绿。该文件属可观测性线产物，本条线仅负责让镜像与磁盘一致，未改其业务逻辑。
- **时序竞争 / 依赖顺序**：`depends_on` 以 healthcheck healthy 为准；播种在应用 `/ready` 返回 200 之后执行。

### 4.2 夹具相对时间重排后的复跑（run4，干净重建）

夹具事件时间由「播种当天」回溯重排（原始日序保留，映射到 `播种日 - 跨度 … 播种日 - 1`，业务时区 +08:00）。`down -v` 全新重建 → 播种 → 全量复跑，落库事件日期 `2026-10-18 … 2026-11-16`，全部落在近 30 天窗口内。

受影响及趋势相关套件复跑结果：

| 套件 | 文件 | 结果 | 耗时 |
|---|---|---|---|
| 数据完整性 | `tests/test_data_integrity.py` | PASS | 3.4s |
| 场景库 | `tests/test_scenarios.py` | PASS | 2.2s |
| 性能与稳定性 | `tests/test_performance.py` | PASS | 0.2s |
| 容器端到端 | `tests/test_e2e_container.py` | PASS | 0.3s |
| MCP v2 结构与行为（含体重趋势） | `tests/test_mcp_tools.py` | PASS | 0.9s |
| 全端点探测 | `tests/probe_endpoints.py` | PASS | 0.4s |

run4 总览行原文：

```
结果：21 通过 / 2 失败，共 23 套，耗时 23.3s
```

21 套原有非 LLM 仍全部 PASS；2 套 FAIL 与 §6 归属一致，未因重排新增回归。日志见 `logs/test/run4.log`。

### 4.3 补种 `default` 基准档案后的全量复跑（run5，干净重建）

播种脚本补入 `user_id='default'` 基准行与三个 demo 账号档案（本轮临时来源为本机 profiles JSON；run6 已切换为仓库内权威来源，见 §4.4、§6.1），干净重建 → 播种 → 全量复跑。

run5 总览行原文：

```
结果：23 通过 / 0 失败，共 23 套，耗时 46.2s
```

23 套非 LLM 套件全部 PASS；此前失败的「注册空白档案」「MCP 工具调用日志」本轮均 PASS（后者归属可观测性线，见 §6.2）。日志见 `logs/test/run5.log`。

### 4.4 播种来源改为仓库内权威数据后的全量复跑（run6，干净重建）

播种来源从本机 `backend/profiles/*.json` 切换为仓库内可追踪来源（`DEFAULT_PROFILE` 常量 + 仓库内 `scripts/fixtures/demo_users.json`，见 §6.1）；移除测试栈对 `backend/profiles` 的只读挂载，使测试栈形态与真实部署一致。干净重建 → 播种 → 全量复跑。

run6 总览行原文：

```
结果：23 通过 / 0 失败，共 23 套，耗时 25.4s
```

23 套非 LLM 套件全部 PASS。日志见 `logs/test/run6.log`。

## 5. LLM 套件实测结果（测试栈内，真实 key）

容器内环境核验：`LLM_BASE_URL=https://discovery-api.intern-ai.org.cn/v1`，`LLM_MODEL=deepseek-v4.1-flash-1017`，`LLM_API_KEY` 已透传（脱敏），`JWT_SECRET` / `ADMIN_TOKEN` 已设置。

| 套件 | 文件 | 结果 | 耗时 | 总览行原文 |
|---|---|---|---|---|
| 前端登录流程 | `tests/test_frontend_auth_flow.py` | PASS | 6.1s | `结果：1 通过 / 0 失败，共 1 套，耗时 6.1s` |
| 话题边界 | `tests/test_topic_scope.py` | PASS | 24.5s | `结果：1 通过 / 0 失败，共 1 套，耗时 24.5s` |
| 真实 LLM 全功能 | `tests/test_llm_live.py` | PASS | 37.9s | `结果：1 通过 / 0 失败，共 1 套，耗时 37.9s` |

三套均无 429 限流、无 SKIP 残留；日志见 `logs/test/llm1.log`、`llm2.log`、`llm3.log`。

## 6. 问题归属与处理状态

### 6.1 `tests/test_registration_blank.py`：播种缺口已由隔离线补齐（已解决）

测试断言 `DEFAULT_PROFILE` 的键集合与 PG `default` 行键集合一致（防两套默认档案漂移）。干净重建的隔离测试库初始为空，缺少 `user_id='default'` 基准行，首轮报：

```
AssertionError: PG default row missing
```

这是播种缺口，不是测试写错；断言未放宽、测试文件归属数据治理线且未被本条线改动。由隔离线在播种脚本中补齐：

- **为何测试库也要保留 `default` 行**：该断言跨库比对「代码基准 `DEFAULT_PROFILE` ↔ 库内 `default` 行」的键集合；测试库若不播种基准行，防漂移断言就无对象可比对，隔离测试无法覆盖这条保护。
- **共用基准约定**：测试库与业务库共用同一份档案基准；播种只是把这份基准落进隔离库，不复制业务运行数据。

**播种数据来源（仓库内可追踪，换机器 / 云上首次部署不依赖本机产物）**：

| 播种行 | 权威来源（仓库内） | 可选本机覆盖（gitignored，缺失不报错） |
|---|---|---|
| `default` | 代码常量 `backend/storage/defaults.py::DEFAULT_PROFILE` | `backend/profiles/default.json`（存在则覆盖，不存在回落常量） |
| `demo_xiaoming` | 仓库内 `scripts/fixtures/demo_users.json` → `users[].profile` | `backend/profiles/demo_xiaoming.json` |
| `demo_xiaohong` | 仓库内 `scripts/fixtures/demo_users.json` → `users[].profile` | `backend/profiles/demo_xiaohong.json` |
| `demo_xiaowang` | 仓库内 `scripts/fixtures/demo_users.json` → `users[].profile` | `backend/profiles/demo_xiaowang.json` |
| 其余 4 个演示 persona（cgm/glp1/recomp/sleep_stress） | `tests/fixtures/demo_fixture.json` 快照 | — |

> `backend/profiles/*.json` 同时被 `.gitignore` 与 `.dockerignore` 排除，是本机运行时产物，不在仓库里；因此播种**不把它当权威来源**。`scripts/fixtures/demo_users.json` 已用 `git ls-files` 确认被跟踪。
> 内容核对：三个 demo 的个人字段（姓名/性别/身高/体重/目标体重等）在 `scripts/fixtures/demo_users.json` 与本机 profiles JSON 间一致；差异仅为本机快照补全的空列表与 `created_at/updated_at/max_history` 等元数据键。**以仓库内 `scripts/fixtures/demo_users.json` 为准**。

**两条路径实测**（同一测试栈）：

| 场景 | profiles 目录内 JSON | 播种行数 | `test_registration_blank.py` |
|---|---|---|---|
| 回落路径（缺本机 JSON，模拟干净 clone / 云上首部署） | 0 个文件 | 8（`default` + 7 演示） | `ALL REGISTRATION-BLANK CHECKS PASSED`，退出 0 |
| 覆盖路径（临时放入本机 JSON，仅容器内操作，未改仓库） | 4 个文件 | 8（`default` + 7 演示） | `ALL REGISTRATION-BLANK CHECKS PASSED`，退出 0 |

经 runner 单套：`结果：1 通过 / 0 失败，共 1 套，耗时 2.6s`。重复播种无主键冲突、无重复行。

### 6.2 `tests/test_mcp_tool_logging.py`：归属可观测性 / 日志实现线（run5 已 PASS）

早期失败项：`log file has at least one mcp_tool= line 0 in ./logs/app.log`。当时根因属日志实现口径——套件在子进程内直调 MCP 工具，进程内未装配 root 文件 handler，`mcp_tool=` 行只进 stderr 不落 `app.log`。**这不是测试隔离线的缺陷**：隔离栈日志挂载 `./logs/test:/app/logs`、`LOG_FILE=/app/logs/app.log` 注入正确，长驻进程请求日志落盘正常。

run5 该套件已随可观测性线侧修复 PASS（2.8s），`app.log` 内已出现 `mcp_tool=` / `llm_call=` 行。本条线未放宽该断言、未改该测试；其最终口径以可观测性线交付物为准。

### 6.3 已处理：夹具事件时间戳改为相对播种当天生成

原夹具事件日期钉在 2026-10-17…11-15，约 30 天后会掉出趋势窗口。已在播种脚本中按播种当天回溯重排（见 §4.2），任意时间播种都落在近 30 天窗口内；复跑无回归。此项从遗留清单移除。

### 6.4 compose 项目名已与业务栈拆分

`docker-compose.test.yml` 顶层声明 `name: tmp-p1-test`，业务栈 `docker-compose.yml` 为 `name: p1-slimtrack-mcp`，两个项目标签独立，测试栈 `down` 不会再按 project 标签波及业务容器。操作测试栈仍**不要**加 `--remove-orphans`；`down -v` 只删除测试栈声明的卷（`p1d_slimtrack_test_pgdata`），业务卷逐一核对完好。

## 7. 复现命令（Windows 宿主机，可直接复制）

> **警告：测试栈项目名 `tmp-p1-test` 与业务栈 `p1-slimtrack-mcp` 已拆分，但任何命令都**不要**加 `--remove-orphans`，避免误删 / 重建其他项目容器。`down -v` 只删除本测试栈在 `docker-compose.test.yml` 里声明的卷（`p1d_slimtrack_test_pgdata`）。

```powershell
cd C:\ProjectYeb\P1D

# 1. 拉起隔离测试栈并构建镜像（PG/Redis healthy 后才启动测试应用）
docker compose -f docker-compose.test.yml up -d --build

# 2. 等待就绪后播种演示夹具（幂等，可重跑；事件日期按播种当天回溯重排；
#    default 取自 DEFAULT_PROFILE 常量，三个 demo 取自 demo_users.json，不依赖本机 profiles JSON）
docker compose -f docker-compose.test.yml exec test-app python scripts/seed_test_demo.py

# 3. 跑非 LLM 套件
docker compose -f docker-compose.test.yml exec test-app python run_tests.py

# 4. 跑含真实 LLM 的全量（或按需 --only 单套）
docker compose -f docker-compose.test.yml exec test-app python run_tests.py --llm

# 干净重建复现（仅删测试卷，业务卷不受影响；严禁加 --remove-orphans）
docker compose -f docker-compose.test.yml down -v
docker compose -f docker-compose.test.yml up -d --build
docker compose -f docker-compose.test.yml exec test-app python scripts/seed_test_demo.py
docker compose -f docker-compose.test.yml exec test-app python run_tests.py
```

干净重建已实测：`down -v` 仅移除 `p1d_slimtrack_test_pgdata`；重建后播种输出 `[seed] 7 profiles, 261 events written`，落库事件日期落在近 30 天窗口内，`/ready` 返回 200，终轮结果同 §4、§4.2。

## 8. 改动文件清单（本条线）

新建：

- `C:\ProjectYeb\P1D\docker-compose.test.yml`（三服务隔离栈；日志挂载 `./logs/test:/app/logs`；不挂载本机 profiles 目录）
- `C:\ProjectYeb\P1D\tests\fixtures\demo_fixture.json`（快照数据 + `date_basis` 基准说明；绝对日期不供运行时依赖）
- `C:\ProjectYeb\P1D\tests\fixtures\export_demo.sql`（只读导出辅助查询）
- `C:\ProjectYeb\P1D\scripts\seed_test_demo.py`（幂等播种；`_rebase_events` 按播种当天回溯重排事件日期；`default` 取自 `DEFAULT_PROFILE` 常量，三个 demo 取自 `scripts/fixtures/demo_users.json`，本机 profiles JSON 仅作可选覆盖）
- `C:\ProjectYeb\P1D\docs\release\2026-11-16-test-isolation.md`

修改：

- `C:\ProjectYeb\P1D\run_tests.py`
- `C:\ProjectYeb\P1D\tests\probe_endpoints.py`
- `C:\ProjectYeb\P1D\tests\test_admin.py`
- `C:\ProjectYeb\P1D\tests\test_concurrency.py`
- `C:\ProjectYeb\P1D\tests\test_disclaimer.py`
- `C:\ProjectYeb\P1D\tests\test_e2e_container.py`
- `C:\ProjectYeb\P1D\tests\test_frontend_auth_flow.py`
- `C:\ProjectYeb\P1D\tests\test_llm_live.py`
- `C:\ProjectYeb\P1D\tests\test_logging.py`
- `C:\ProjectYeb\P1D\tests\test_migrations.py`
- `C:\ProjectYeb\P1D\tests\test_multi_tenant.py`
- `C:\ProjectYeb\P1D\tests\test_performance.py`
- `C:\ProjectYeb\P1D\tests\test_scenarios.py`
- `C:\ProjectYeb\P1D\tests\test_topic_scope.py`
- `C:\ProjectYeb\P1D\tests\test_weather.py`

未触碰（其他分线产物）：`backend/mcp_server/tool_logging.py`、`tests/test_mcp_tool_logging.py`、`tests/test_registration_blank.py`、`scripts/cleanup_test_data_2026-11-16.py`、`backend/agent.py`、`backend/logging_setup.py`、`backend/request_log.py`、`backend/mcp_server/__init__.py`、`Dockerfile`、`docker-compose.yml`、`.gitignore`。

未执行任何 git 写操作（无 add / commit / stash / checkout），改动留在工作区由主控统一提交。

---

## 9. 终局复核（主控统一执行，2026-11-16 20:2x）

| 项 | 命令 | 结果 |
|---|---|---|
| 非 LLM 全量 | `docker compose -f docker-compose.test.yml exec -T test-app python run_tests.py` | 23 通过 / 0 失败，26.6s |
| 话题边界 | `... run_tests.py --llm --only topic` | PASS，70.0s |
| 真实 LLM 全功能 | `... run_tests.py --llm --only llm_live` | PASS，55.3s |
| 前端登录流程 | 含在被系统中断的那次全量 run 中 | PASS，4.3s |
| 业务镜像一致性 | `sha256sum /app/backend/logging_setup.py` 等三个文件 | 与工作区逐一相同 |
| 健康检查 | `docker inspect slimtrack-mcp` 的 `Health.Status` | healthy |
| 业务库终态 | `psql` 计数 | users=2（demo_a/demo_b）、profiles=6（4 个演示档案 + 2 个账号）、events=169、conv=30 |
| 演示链路 | 首页 / 注册空白档案 / 登录 / 聊天 / 健康报告 / 场景加载 | 全部通过，聊天与报告均非降级 |

备注：全量测试第一次执行到第 25 套时被系统终止（exit 137），随后按套件单独补齐，结论一致。