# 2026-11-16 数据治理线：测试数据清理、注册空白档案、默认档案对齐

> **历史口径说明**：本文是 2026-11-16 的历史验收记录，文中业务端口（`11111` / `11131` / `11141`）、旧内部映射 `5433`、旧测试栈 `5434` / `6382` / `8002`、容器内 `8001` 与当时实测结果均为旧时代原貌，保留不改，请勿照此操作。现行拓扑为 web `12301` / API `12401` / PG `12501` / Redis `12601` / 探针 `12701`，详见 [../PORTS_AND_TRUST_DOMAIN.md](../../engineering/PORTS_AND_TRUST_DOMAIN.md)。

> 范围：业务库测试数据清理（先备份）、注册逻辑改为发放空白档案、统一两套默认档案。
> 边界：未触碰 `tests/` 既有测试文件、`run_tests.py`、日志实现、Dockerfile、`docker-compose.yml`、`backend/agent.py`、`backend/mcp_server/*`（并行分线产物）。未执行任何 git 写操作（无 add / commit / stash / checkout）。
> 操作对象仅限容器 `slimtrack-pg`（5433，库 `slimtrack`）与 `slimtrack-mcp`（8001）；旧容器 `slimtrack`（8000）及其它项目容器未触碰。

## 1. 备份（删除前完成，已做还原核对）

### 1.1 备份落盘

- 方式：容器内 `pg_dump -U slimtrack -d slimtrack --format=plain` 导出到容器 `/tmp`，再 `docker cp` 到宿主机；未使用 PowerShell `>` 管道重定向。
- 路径：`C:\FinalProjectYeb\P1FSlimTrack\archive\backups\pre_cleanup_2026-11-16.sql`
- 大小：**6,735,514 字节（≈6.42 MiB）**，12,222 行，UTF-8 无 BOM。
- `archive/backups/` 已加入 `.gitignore`，大备份不进 git。

### 1.2 可读性验证（文件内 grep 计数）

| 标记 | 命中 |
| --- | --- |
| `CREATE TABLE` | 8 |
| `COPY` 段 | 8 |
| `demo_xiaoming` | 58 |
| `demo_xiaohong` | 31 |
| `demo_xiaowang` | 56 |
| `陈明` | 2014 |

备份内各 `COPY` 段数据行数（与源库基线一致）：

| 表 | 备份内行数 |
| --- | ---: |
| app_users | 583 |
| user_profiles | 834 |
| health_events | 1582 |
| nutrition_logs | 1101 |
| sleep_logs | 246 |
| conversation_messages | 6836 |
| tenant_audit | 372 |
| alembic_version | 1 |

### 1.3 还原核对（强证据）

- 在同一 `slimtrack-pg` 实例新建临时库 `slimtrack_restore_check`，把备份恢复进去。
- 7 张业务表行数与源库逐一相等（app_users 583 / user_profiles 834 / health_events 1582 / nutrition_logs 1101 / sleep_logs 246 / conversation_messages 6836 / tenant_audit 372）。
- 临时库内 4 行白名单档案（default / demo_xiaoming / demo_xiaohong / demo_xiaowang）在位；`health_events` 中 `demo_%` 事件 261 条。
- 核对完成后 `dropdb --force` 删除该临时库；`pg_database` 查询 0 行确认已不存在。**只删了这一个临时库。**

## 2. 清理预演对账（删除前）

保留白名单：`default`、`demo_xiaoming`、`demo_xiaohong`、`demo_xiaowang`。

| 表 | 基线首快照 | 预演 total | 保留 retained | 将删除 to_delete | 任务预期基线 | 对账 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| app_users | 583 | 583 | 0 | 583 | 583 | ✓ |
| user_profiles | 834 | 834 | 4 | 830 | 834 | ✓（保留 4 行后删 830） |
| health_events | 1582 | 1582 | 169 | 1413 | 1582 | ✓ |
| nutrition_logs | 1101 | 1101 | 0 | 1101 | 1101 | ✓ |
| sleep_logs | 246 | 246 | 0 | 246 | — | — |
| conversation_messages | 6836 | 6842 | 32 | 6810 | — | 会话期间并行探测 +6，非白名单照删 |
| tenant_audit | 372 | 372 | 0 | 372 | — | — |

孤儿档案口径：

- plain（档案在 `app_users` 中无对应账号，不含白名单口径）：**347**，与预期 347 ✓。
- 非白名单孤儿：343（347 减去 4 行白名单演示档案——它们本就没有 `app_users` 账号）。

对账结论：四项关键预期（账号 583、档案 834、健康事件 1582、营养 1101、孤儿 347）全部对上，未发现需要停下来排查的偏差，才进入删除。

补充：`demo_cgm / demo_glp1 / demo_recomp / demo_sleep_stress` 是场景加载租户，不在保留白名单内，其事件（121 条 `health_events`）一并删除；场景可由 `/api/v1/demos/{id}/load` 重新加载。

## 3. 清理脚本与两次执行记录

脚本：`scripts/cleanup_test_data_2026-11-16.py`

- 白名单常量内置；默认 **dry-run**，必须显式 `--apply` 才写入。
- `--apply` 在**单个事务**内按 明细/日志/审计 → 档案 → 账号 顺序删除，任一语句失败整体回滚。
- 幂等可重跑：删除后再跑，所有 `to_delete` 为 0。
- 仅允许连到库名 `slimtrack`；以管理员（超级用户）DSN 连接，绕过 FORCE RLS 跨租户清理。
- 运行环境：宿主机无 psycopg，脚本在 `slimtrack-mcp` 容器内执行（`DATABASE_ADMIN_URL` 指向 `postgres:5432` 超级用户）。

### 3.1 dry-run 记录（删除前）

```
== 预演统计（dry-run） ==
table                       total  retained  to_delete
conversation_messages        6842        32       6810
tenant_audit                  372         0        372
health_events                1582       169       1413
nutrition_logs               1101         0       1101
sleep_logs                    246         0        246
user_profiles                 834         4        830
app_users                     583         0        583
orphans_plain=347  orphans_non_whitelist=343
（dry-run，未写入任何数据）
```

### 3.2 实跑记录（--apply）

实跑删除行数：

| 表 | 删除行数 |
| --- | ---: |
| conversation_messages | 6810 |
| tenant_audit | 372 |
| health_events | 1413 |
| nutrition_logs | 1101 |
| sleep_logs | 246 |
| user_profiles | 830 |
| app_users | 583 |

脚本内置删除后自检：非白名单残留 0、非白名单孤儿 0，输出「自检通过：业务库仅剩白名单演示档案及其数据」。

## 4. 删除后核验

### 4.1 最终行数

| 表 | 最终行数 |
| --- | ---: |
| app_users | 0 |
| user_profiles | 4 |
| health_events | 169 |
| nutrition_logs | 0 |
| sleep_logs | 0 |
| conversation_messages | 32 |
| tenant_audit | 0 |

- 跨表非白名单残留（health_events / conversation_messages / nutrition_logs / sleep_logs / tenant_audit 联合）：**0**。
- 非白名单孤儿档案：**0**；plain 孤儿 4（即 4 行白名单演示档案，按设计无 `app_users` 账号）。

### 4.2 四行保留档案确认

| user_id | name | gender | height | weight | goal_weight |
| --- | --- | --- | ---: | ---: | ---: |
| default | 陈明 | 男 | 176 | 78.6 | 72.0 |
| demo_xiaoming | 小明 | male | 175 | 72.5 | 68.0 |
| demo_xiaohong | 小红 | female | 162 | 58.0 | 52.0 |
| demo_xiaowang | 小王 | male | 178 | 84.2 | 75.0 |

三个 demo 档案与 `scripts/fixtures/demo_users.json` 种子标量一致，未被改动。

### 4.3 演示端点

- `GET /api/v1/demos` → **200**，场景齐全：`glp1, cgm, recomp, sleep_stress`。
- `GET /api/v1/users/demo_xiaoming/snapshot` → **200**
- `GET /api/v1/users/demo_xiaohong/snapshot` → **200**
- `GET /api/v1/users/demo_xiaowang/snapshot` → **200**
- `GET /api/v1/users/default/snapshot` → **200**

## 5. 注册发放空白档案

### 5.1 根因改动

`backend/api_v2.py` 注册端点原先 `save_profile(user_id, get_profile("default"))`，新账号复制了默认演示档案（442 个档案 name 为「陈明」的根因）。

改为：

```python
from .storage.defaults import blank_profile
...
# New tenant starts from a blank profile — never the demo skeleton.
save_profile(user_id, blank_profile())
```

### 5.2 `blank_profile()` 字段取值与理由

新增于 `backend/storage/defaults.py`，与 `DEFAULT_PROFILE` 同键集合（26 键）。

| 字段 | 空白取值 | 取舍理由 |
| --- | --- | --- |
| name | `""` | 文本，无演示姓名 |
| gender | `""` | 文本 |
| height | `0` | 数值型；falsy，BMI/守卫逻辑跳过，不触发除零 |
| weight | `0` | 同上 |
| goal_weight | `0` | 同上 |
| age | `0` | 同上；MCP 侧 `age = int(num(age) or 0) or None` 归为空 |
| city | `""` | 文本 |
| activity_level | `""` | 文本 |
| tdee | `""` | 常量里是带千分位的字符串；`num()` 解析空串归 None |
| daily_intake | `""` | 同上 |
| weekly_loss_target | `0` | 数值型 |
| bmi | `0` | 数值型；守卫跳过重算 |
| exercise_preferences | `[]` | 偏好列表置空 |
| product_preferences | `[]` | 偏好列表置空 |
| dietary_preferences | `""` | 文本 |
| favorite_foods | `""` | 文本 |
| caution_notes | `""` | 文本 |
| food_dislikes | `[]` | 列表置空 |
| food_likes | `[]` | 列表置空 |
| allergies | `[]` | 列表置空 |
| dietary_restrictions | `[]` | 列表置空 |
| conversation_history | `[]` | 历史置空 |
| max_history | `30` | 保留默认，沿用常量 |
| created_at | `""` | 时间戳占位 |
| updated_at | `""` | 时间戳占位 |
| meal_pattern | `""` | 文本 |

未保留任何演示人物具体值：「陈明」、176、78.6、72.0、68.1 均不出现在空白档案中。

### 5.3 消费方扫描（空白值不会崩）

| 消费方 | 容错结论 |
| --- | --- |
| `backend/report_context.py` | `num()` 对 `""`/`None` 归 None、对数值返回浮点；BMI/体重判断均有 truthy 守卫 |
| `backend/data_store.py` | BMI 重算 `if height:` 守卫，外层 try/except |
| `backend/user_profiles.py` | BMI 重算 `if height and weight:` 守卫 |
| `backend/mcp_server/service.py` | age `or 0) or None`；饮水目标缺省 2000；摄入/目标体重均有守卫 |
| `backend/mcp_server/tools_read.py` | 同口径空值守卫 |
| `backend/agent.py` | 直接 `profile['key']` 取键；空白档案同键集，无 KeyError；f-string 渲染空/0，无 `int()/float()` 强转 |
| 前端 `SlimTrack_files/app.js` | `toNum/parseFloat` 后 falsy 守卫，空串/0 不落入状态 |

实测探针账号落库档案（清理前抓取）：`name=""`、`gender=""`、`height=0`、`weight=0`、`goal_weight=0`、`age=0`、`tdee=""`、`daily_intake=""`、偏好列表 0 项、对话历史 0 条。

## 6. 两套默认档案对齐

### 6.1 使用方排查

- **PG `default` 行**：v1 匿名端点 `/profile/default`、`/users/default/snapshot` 等读取（前端匿名态 `user_id=default`）；注册原先的 `get_profile("default")` 兜底（本次已移除）。`seed_demo.py` 只播种三个 demo 账号，不写 `default` 行。
- **代码常量 `DEFAULT_PROFILE`**：`postgres.py` / `sqlmodel_store.py` 读取时的合并兜底、`merge()` 首插骨架、`demo_scenarios.py` 场景合并基。
- **`backend/profiles/default.json`**：现行代码无读取，属 gitignored 运行时遗留产物。

### 6.2 权威来源决定

**以代码常量 `DEFAULT_PROFILE` 为权威来源**，PG 行与 JSON 为派生副本。

理由：常量编译进两个存储后端与场景构建器；DB 行和 JSON 没有再生机制，正是两边各自被手改后漂移的原因。既有 fallback 与测试依赖常量兜底的 `name=陈明`、`height=176`，因此常量的旧演示基线值**保留不动**；新租户经过 `blank_profile()`，不再读这个兜底骨架。

### 6.3 键集合 diff 与同步结果

对齐前：常量 25 键、PG 25 键；常量独有 `city`，PG 独有 `meal_pattern`。

对齐后统一为并集 **26 键**：

- 常量补 `meal_pattern: ""`。
- PG `default` 行：补 `city: ""`、`meal_pattern: ""`；值同步常量（`goal_weight=72.0`、`tdee="2,650"`、运动/产品偏好、过敏、忌口、忌口清单置空、`conversation_history=[]`）；`created_at` 保留原值，`updated_at` 刷新。
- `backend/profiles/default.json` 由常量重新生成；键集合与值与常量**全等**（程序比对 `True`）。
- PG 行键集合与常量键集合比对：26 == 26，无缺键、无多余键。
- 三个 demo 档案内容未改。

## 7. 新增测试文件

`tests/test_registration_blank.py`

**断言 A（注册空白档案，真实 HTTP）**

1. 注册新账号 → `GET /api/v2/profile`；
2. 档案键集合 == `DEFAULT_PROFILE` 键集合；
3. `name` 为空且不含「陈明」；
4. `height / weight / goal_weight` 不属于 `{176, 78.6, 72.0, 68.1}`；
5. 7 个列表字段为空列表；
6. 反向校验 `blank_profile()` 同样不含演示值。

**断言 B（默认档案防漂移）**

- PG `default` 行键集合 == `DEFAULT_PROFILE` 键集合。
- 全新隔离测试库没有 `default` 基准行时，测试从常量幂等插入一行基准档案再比对；已有行原样比对、不覆盖。

**环境变量**

- `SLIMTRACK_BASE_URL`（默认 `http://127.0.0.1:8001`，代码内不硬编码端口）；
- `DATABASE_ADMIN_URL` 未设置时回退 `backend.config.DATABASE_ADMIN_URL`。

**验证方式与结果**

- 在 `slimtrack-mcp` 容器内、`SLIMTRACK_BASE_URL=http://localhost:8001` 实跑：`ALL REGISTRATION-BLANK CHECKS PASSED`。
- 防漂移断言另在业务库直连复核：PG 26 键 == 常量 26 键，无缺/余。
- 测试注册产生的探针账号已由清理脚本回收，业务库回到第 4 节的干净状态。

## 8. 改动文件清单（本线）

| 文件 | 改动 |
| --- | --- |
| `backend/api_v2.py` | 注册改发 `blank_profile()`；新增对应 import |
| `backend/storage/defaults.py` | 补 `meal_pattern` 键；新增 `blank_profile()` |
| `backend/profiles/default.json` | 按常量重新生成（gitignored 运行时产物） |
| `scripts/cleanup_test_data_2026-11-16.py` | 白名单 / dry-run / 事务 / 幂等清理脚本（新增） |
| `tests/test_registration_blank.py` | 注册空白档案 + 默认档案防漂移测试（新增） |
| `.gitignore` | 新增 `archive/backups/` |
| `archive/backups/pre_cleanup_2026-11-16.sql` | 清理前备份（gitignored） |
| `docs/release/2026-11-16-data-and-registration.md` | 本文档 |

## 9. 待验收复核点 / 遗留

1. **常量仍保留旧演示基线值**：`DEFAULT_PROFILE` 的「陈明 / 176 / 78.6 / 72.0 / 34」是既有 fallback 与测试（如 `test_storage_cache.py` 兜底姓名、`test_data_integrity.py` 兜底身高 176）所依赖的；新租户走 `blank_profile()`，不经过它。若验收要求常量也彻底中立，需同步调整既有兜底断言，属另一条改动。
2. **匿名视图空态**：PG `default` 行的旧演示对话历史在对齐时清空；v1 匿名视图在显式加载 demo 场景前显示骨架空态，符合「重置即空白、演示靠场景加载」的口径。
3. **Redis 缓存未主动清**：已删租户的缓存键未刷库，按 TTL 自然失效；未动 Redis 容器。
4. **测试栈首跑**：隔离栈（5434 / 6382 / 8002）就绪后随 `run_tests.py` 复跑本测试；「空库插入基准行」的播种分支尚未在空库上实跑过一次，首跑时留意断言 B。
5. **备份含测试期个人化数据**：`archive/backups/` 已入 gitignore，勿提交；如需长期留存请另行加密归档。
6. 未触碰并行分线文件；工作区中不属于本线的改动（Dockerfile、`backend/agent.py`、日志、`mcp_server/*`、`run_tests.py`、其它 `tests/`、`docker-compose.test.yml` 等）保持原样，未回滚、未 checkout。

