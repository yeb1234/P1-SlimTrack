# 多租户设计

> 一句话：**隔离靠身份，不靠参数**；**公平靠配额，不靠自觉**。

## 1. 隔离的四个层次

多租户不只是"看不到别人的数据"，还有"用不垮别人的资源"。四条线各自独立：

| 层 | 问题 | 实现 |
|---|---|---|
| 数据 | A 能不能读到/改写 B 的记录 | token 派生 user_id + 仓储层强制过滤 + RLS 兜底 |
| 缓存 | A 的数据会不会出现在 B 的响应里 | 所有缓存键前缀带 user_id |
| 计算 | A 的长连接/大请求会不会挤掉 B | Agent 实例 LRU 上限 + 连接池上限 |
| 预算 | A 会不会把 AI 额度用光 | 每租户 LLM 日配额 + 每租户数据量上限 |

---

## 2. 数据层

**唯一的身份来源是 token。** `current_user_id` 依赖从 JWT 解出 `sub`，请求体/查询参数里的 `user_id` 一律忽略：

```python
@router.post("/events")
def create_event(body: EventIn, user_id: str = Depends(current_user_id)):
    ...
```

这不是"校验参数是否匹配"，而是**参数根本不参与决策**——伪造无从谈起。

三道防线：

1. **应用层**：仓储方法签名强制带 `user_id`，调用方没有"漏传"的选项。
2. **数据库层**：所有业务表启用 RLS，即使某条查询写漏了 `WHERE user_id`，PG 也会按会话变量过滤。
3. **测试层**：`test_v2` 里有一条专门构造"A 的 token + B 的 user_id"的用例，验证落库后仍归 A。

### v1 也走同一身份

`/api/v1` 的账号级接口不再信任 query/body 里的 `user_id`，而是复用同一套 Bearer 校验：

- 有 token：`sub` 是唯一身份，客户端传的 `user_id` 被忽略。
- 路径里写了别人的 ID：返回 403，而不是静默替换。
- 没有 token：账号级请求返回 401；`/api/v1/demos` 列表和天气等公开端点除外。
- 匿名演示：前端先调 `POST /api/v2/auth/demo` 换一枚 `scope=demo` 的短期 JWT。它只能落在 `default` 演示租户，调 v2 账号面会被拒绝；生产可用 `DEMO_LOGIN_ENABLED=false` 关闭。
- MCP 内部调用：MCP 服务端按工具参数里的租户即时签发 300 秒 `scope=mcp` JWT，`sub` 就是该租户；后端仍走同一 Bearer 校验。这个 scope 只能由持有 `JWT_SECRET` 的服务端产生，外部客户端拿不到，也不能伪造 `user_id`。
- 测试栈的 `V1_AUTH_MODE=legacy` 只是旧夹具兼容开关，生产默认 `jwt`。

### 删除账号时的 token 问题

JWT 是无状态的：账号删了，已签发的 token 在过期前仍然密码学有效。
所以 `current_user_id` 里加了一道**租户存在性检查**（60 秒缓存，不是每请求打 DB）：

```python
if not _tenant_exists(user_id):
    raise 401 "Account no longer exists"
```

删除时写入 `tenant:exists:{uid} = False`，旧 token 立刻失效。
实测：注销后同一 token 从 200 变 401。

---

## 3. 缓存层

所有键必须带租户前缀，否则会串号：

```python
def profile_key(uid): return f"slimtrack:profile:{uid}"
def snapshot_key(uid): return f"slimtrack:snapshot:{uid}"
def events_key(uid): return f"slimtrack:events:{uid}"
def agent_key(uid): return f"slimtrack:agent:{uid}"
```

`invalidate_user(uid)` 只清这一个租户的四个键，不影响其他人。

**容量**：L1 是 256 条上限，每租户约 4 条 → 约 **64 个活跃租户**。
超过后 LRU 淘汰，命中率下降但数据仍然正确（Redis L2 兜底，实测 94.5% 命中）。

---

## 4. 计算层

### Agent 实例

每个租户有一个 `SlimTrackAgent`，持有对话历史和 LLM 客户端。这是内存里最贵的对象，因此：

```python
MAX_AGENTS = 64          # 上限
TTL_SECONDS = 1800       # 30 分钟不用就回收
# LRU 淘汰，超限时踢掉最久未用的那个
```

**64 与 L1 缓存的 64 个活跃租户是对齐的**——不会出现"缓存还在、Agent 已被踢"的错配。

代价：被淘汰的租户下次请求要重建 Agent（历史从库里读回）。这是可接受的，因为重建只需要一次查询。

### 连接池

共享，但有上限（`DB_POOL_MAX=10` 每副本）。这是正确的：连接是稀缺资源，不该按租户切分——租户数量会让总数爆炸。

单租户无法占满连接池，因为每个请求只借一条、用完立刻归还。

---

## 5. 预算层

两个共享资源需要按租户设天花板（`backend/core/quotas.py`）：

| 资源 | 上限 | 依据 |
|---|---|---|
| 事件条数 | 20,000 / 租户 | 一天记 3 餐 + 1 次体重，10 年约 15k；留出余量 |
| LLM 调用 | 300 次 / 天 / 租户 | 正常使用每天 5–20 次；防止客户端循环把额度打光 |

超限行为是**明确的拒绝**，不是静默降级：

- 写事件 → `429`，文案说明是配额而不是故障
- AI 调用 → `429` + 今日剩余次数

计数用缓存实现，读写非原子。对"防滥用"这个目的，几分钟内漂移几次没有影响；换成 Lua 脚本或 INCRBY 换不来实际收益，反而增加复杂度。

---

## 6. 生命周期

```
注册 → 使用 → （导出） → 注销
```

**注销**：`DELETE /api/v2/me`，只能删自己（user_id 来自 token）。

顺序是刻意安排的：

```python
events.replace([]) → nutrition.clear → sleep.clear → conversations.clear
→ profiles.delete → users.delete_user → invalidate_user → agent drop
```

业务数据先删、凭证最后删。中途失败时账号仍然存在，用户能重新登录再试一次；
反过来做会留下"能登录但数据已删"的空壳账号。

---

## 7. 已知取舍

| 取舍 | 影响 | 为什么这样 |
|---|---|---|
| **公开 demo token** | 任何人都能换到 `scope=demo`，只能读写 `default` 演示租户 | 保留无账号演示体验；它进不了 v2 账号面，也访问不了其他租户。严格部署可关闭 `DEMO_LOGIN_ENABLED` |
| **限流按 IP** | NAT 后的用户共享配额 | 按账号限流需要先鉴权，而限流必须在鉴权之前生效（否则爆破无成本）。当前用 IP + 可选 XFF 折中 |
| **JWT 无法批量吊销** | 改密码不会踢掉其他设备 | 靠缩短 TTL + Redis 黑名单；彻底解决需要引入 token 版本号 |
| **缓存与 Agent 上限 64** | 第 65 个活跃租户开始互相淘汰 | 与目标规模匹配（中小企业内部工具）；要扩容先加副本，不是调大这个数 |
| **无租户级指标** | 查不到"哪个用户慢" | 指标按 path 聚合。多租户排障需要时再加 user_id 标签（基数会涨，需谨慎） |

---

## 8. 容量估算

以"中小企业内部工具"为目标规模：

| 维度 | 单副本容量 | 瓶颈 |
|---|---|---|
| 活跃租户 | ~64（缓存与 Agent 对齐） | L1 容量，不是硬限 |
| 并发请求 | ~600 QPS（4 worker 时 1668） | GIL |
| 数据量 | 每租户 20k 事件 | 配额 |
| 存储 | 1.1k 事件 ≈ 800KB → 20k/租户 ≈ 14MB | 单机 PG 足够数百租户 |

**扩容路径**：加副本（应用无状态）> 加 PG 连接（PgBouncer）> 调大 L1/Agent 上限（最后再做，因为内存会涨）。

---

## 9. 数据库变更

租户状态与配额从 Python 常量挪进了表里。理由是同一个：常量意味着所有租户共享一套规则，改一个租户要发版。

### app_users（5 个新列）

| 列 | 类型 | 默认 | 用途 |
|---|---|---|---|
| `status` | TEXT | `'active'` | `active` / `suspended` / `deleted` |
| `deleted_at` | TIMESTAMPTZ | NULL | 软删除时间，恢复时清空 |
| `last_seen_at` | TIMESTAMPTZ | NULL | 活跃度统计（预留，未写入） |
| `event_quota` | INTEGER | NULL | **NULL 表示用全局默认 20000** |
| `llm_daily_quota` | INTEGER | NULL | **NULL 表示用全局默认 300** |

索引 `idx_users_status`：登录检查与管理端清理都按 status 过滤。

`NULL = 用默认`这个选择很重要——存量账号不用回填，未来改全局默认值也不用批量 UPDATE。

### tenant_audit（新表）

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | BIGSERIAL | |
| `user_id` | TEXT | 谁 |
| `action` | TEXT | `register` / `login_blocked` / `account_deleted` / `account_purged` / `event_quota_exceeded` / `llm_quota_exceeded` |
| `detail` | JSONB | 上下文（用了多少、上限多少） |
| `at` | TIMESTAMPTZ | |

索引 `idx_audit_user_time (user_id, at DESC)`：查"这个用户最近发生了什么"是一次索引扫描。

审计写入是**吞异常**的：审计失败不能连带业务失败。

### 迁移方式

DDL 的权威来源是 `backend/db/alembic/versions/`（Alembic），不再写在 Python 字符串里。
启动时自动升级，带 Postgres advisory lock，所以 `WEB_CONCURRENCY=4` 时四个 worker 不会并发 DDL 打死锁。

`0001_baseline` 把引入 Alembic 之前的 SCHEMA 原样冻结进来，每条语句都带 `IF NOT EXISTS`——
**存量库（表已存在）和全新库（空）会收敛到同一状态**，`alembic_version` 记录已应用。

实测：317 个存量账号自动获得 `status='active'`，无回填脚本；全新空库跑完 `0001`–`0003` 迁移得到 9 张业务表（含 `content_versions`）+ `alembic_version`，5 条 RLS policy；`kanban_state` 由看板 API 首次访问时懒建。

新增变更请走 `docs/engineering/MIGRATIONS.md` 的流程，不要再往 SCHEMA 字符串里加。

### 两阶段删除

```
DELETE /api/v2/me      → status='deleted'，数据全部保留，token 立即失效
POST  /api/v2/me/purge → 物理删除，前置条件是已经软删除
```

**purge 用的是 `_token_only` 依赖，不是 `current_user_id`。**

这里有个必然的矛盾：软删除之后 `current_user_id` 会因为租户不存在而 401，但用户恰恰需要在这个状态下完成最后的清理。`_token_only` 只验签名、不查租户存在性，所以能走完。安全性没有下降——它仍然只能操作 token 里的那个 user_id，而且 purge 是幂等的。

---

## 10. 测试覆盖

`backend/tests/api/test_multi_tenant.py`（17 项）：

- 缓存键按租户隔离（3 项，纯函数）
- A 写入不影响 B、B 读不到 A 的数据（2 项，走 HTTP）
- 注销：数据被删、旧 token 立即失效、无法再登录（5 项）
- LLM 配额：配额内放行、超限拒绝、按租户独立（4 项）
- 事件上限：超限抛 `QuotaExceeded`（1 项，monkeypatch 上限）

加上 `test_v2` 的越权用例和 `test_integrity` 的迁移校验，隔离相关的断言共 30+ 条。
