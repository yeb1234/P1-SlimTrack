# 数据库与缓存改造：设计决策与运行复盘

> 本文记录 SlimTrack 从「JSON 文件 + SQLite」迁到「PostgreSQL + 两级缓存」的完整过程。
> 既作为后续维护和扩容的设计依据，也记录已经发生过的故障与修正。

## 1. 改造前后

| 维度 | 改造前 | 改造后 |
|---|---|---|
| 用户画像 | `profiles/*.json` 全量读写 | PG `user_profiles`（JSONB） |
| 事件日志 | `events/*.json`，追加=读全部+写全部 | PG `health_events`，单行 INSERT + 复合索引 |
| 账号 | SQLite 单表 | PG `app_users` |
| 租户隔离 | 应用层拼 `user_id` | 应用层 + **RLS 行级安全**兜底 |
| 缓存 | 一个 `_agents` 字典 | L1（TTL+LRU）+ L2（Redis）+ singleflight |
| 限流 | 进程内 deque | Redis ZSET 滑动窗口（跨副本一致） |
| 登出 | 无（JWT 无法撤销） | Redis 黑名单，TTL=剩余有效期 |
| 可观测 | 无 | `/ready` + `/api/v2/cache/stats`（命中率/合并次数/L2 keys） |

关键点：**业务调用方一行没改**。`get_profile()` / `append_event()` 等函数签名保持不变，
内部从"直接读写文件"换成"走存储抽象 + 缓存"。

## 2. 关键决策与代价

| 决策 | 理由 | 付出的代价 |
|---|---|---|
| 存储抽象层（Repository） | 可切换后端、集中缓存逻辑、调用方零改动 | 多一层间接，调试时多跳一次 |
| JSONB 存画像而非宽表 | 画像字段随产品演进，改表成本高 | 字段约束靠应用层，DB 不管类型 |
| 共享表 + tenant_id + RLS | 比"每租户一库/schema"运维简单，扩容方便 | 单表数据量大后需分区；RLS 有轻微开销 |
| 非超管角色跑应用 | 超管绕过 RLS，隔离形同虚设 | 多一个角色要管理、授权要维护 |
| 时间字段存 TEXT(ISO8601) | 与旧 JSON 完全兼容、排序等价、零时区歧义 | 范围查询需函数或前缀匹配，丢失 PG 时间类型运算 |
| L1 + L2 两级缓存 | L1 纳秒级挡重复读，L2 跨副本共享 | 一致性变复杂：写要失效两层 |
| 写库后失效缓存（cache-aside） | 实现简单、失败可容忍（TTL 兜底） | 短窗口内可能读到旧值 |
| singleflight 防击穿 | 热点 key 过期不放大成 N 次回源 | 单机有效，跨副本仍需分布式锁/逻辑过期 |
| 限流放 Redis | 进程内计数在 N 副本下等于 N 倍配额 | 每个 API 请求多一次 Redis RTT（~0.2ms） |
| Redis 不可用即降级 | 缓存/限流是增强，不该拖垮主流程 | 降级期间限流不跨副本、登出失效 |

## 3. 真实踩到的坑（都实际发生过）

### 3.1 Repository 接口写成方法，调用方按属性用
- **现象**：`AttributeError: 'function' object has no attribute 'get'`
- **根因**：`base.py` 定义 `def profiles(self)`，业务层写 `storage.profiles.get(...)`
- **解法**：统一改成 `@property`，属性访问更符合仓库模式惯例
- **收获**：抽象层要先定调用风格再写实现，否则改一处牵动所有调用点

### 3.2 psycopg_pool 的 row_factory 位置
- **现象**：`ConnectionPool.__init__() got an unexpected keyword argument 'row_factory'`
- **根因**：psycopg_pool 3.x 把连接参数收进 `kwargs`
- **解法**：`ConnectionPool(dsn, kwargs={"row_factory": dict_row})`
- **收获**：池化库的构造参数 ≠ 连接参数；版本升级先看签名（`inspect.signature`）

### 3.3 超级用户绕过 RLS（最有价值的坑）
- **现象**：RLS 策略建好了，跨租户查询仍能查到别人的行
- **根因**：PG 的 superuser 和 `BYPASSRLS` 角色**永远**不受 RLS 约束；表 owner 默认也绕过
- **解法**：三件事一起做 —— ① `ALTER TABLE ... FORCE ROW LEVEL SECURITY`；
  ② 建 `NOSUPERUSER NOBYPASSRLS` 的应用角色，只授 DML；
  ③ 应用连接用该角色，DDL 用 owner 连接
- **收获**：RLS 不是"开了就安全"，角色模型不对等于没开。`/ready` 现在直接报告 `rls_enforced`

### 3.4 RLS 策略下写数据也要过检查
- **现象**：加了 policy 后 INSERT 报错/被过滤
- **根因**：只写 `USING` 时，`WITH CHECK` 默认复用 `USING`，插入行必须满足
  `user_id = current_setting('app.current_user_id')`
- **解法**：每个事务先 `set_config('app.current_user_id', <id>, true)`（`true`=事务级）
- **收获**：RLS 是"会话上下文驱动"的，连接池复用连接时必须每次重置，否则串租户

### 3.5 在 tenant 连接里又开新连接
- **现象**：`replace()` 先 DELETE 再循环 `append()`，逻辑上正确但事务被切成多段
- **根因**：`append()` 内部又 `pool.connection()`，与当前事务不是同一个
- **解法**：改成在同一连接内批量 INSERT
- **收获**：连接池 + 上下文管理器嵌套时要清楚"我现在在哪个事务里"

### 3.6 国内网络拉不到 Docker Hub 镜像
- **现象**：`failed to resolve reference "docker.io/library/postgres:16-alpine"`
- **解法**：用本地已有的 `docker.m.daocloud.io/library/postgres:16-alpine`
- **收获**：compose 里镜像地址要按部署环境可替换，别硬编码官方源

### 3.7 宿主机端口被占用
- **现象**：5432 / 6379 都被本机 Docker Desktop 代理占着
- **解法**：按冻结拓扑分配宿主端口——web `12301`、API `12401`、PG `12501`、Redis `12601`、监控探针 `12701`；宿主机默认的 5432/6379/80 一律不占。更早的 `11131`（PG）、`11141`（Redis）、`11111`（前端+API 合体）方案已退役，替代关系见 [PORTS_AND_TRUST_DOMAIN.md](PORTS_AND_TRUST_DOMAIN.md) 第 5 节
- **收获**：编排文件里端口要集中管理，冲突时改一处即可

### 3.8 限流配额跨测试进程累积
- **现象**：安全测试原本"第 11 次触发 429"，实际第 7 次就触发
- **根因**：前面鉴权测试已消耗同一 Redis key 的配额
- **解法**：测试开始前 `FLUSHDB`
- **收获**：这恰恰证明 Redis 限流是**跨进程共享**的——是特性不是 bug

### 3.9 对话历史塞在 JSONB 里，并发丢 80%

**旧做法**：`user_profiles.data.conversation_history` 存 JSONB 数组，每次追加都是"读整个 profile → append → 整体写回"。

**实测**：20 个并发追加只留住 4 条 —— 丢 80%。因为每个写者回写的都是自己那份陈旧快照。

**为什么不在 JSONB 上用 `||` 原子追加**：追加能原子（`data || '[...]'`），但"只保留最近 60 条"要写 `jsonb_array_elements + WITH ORDINALITY + jsonb_agg` 子查询，可读性差；而且 30 轮对话反复重写整个数组，写放大不划算。

**新做法**：独立表 `conversation_messages`，append = 一条 INSERT + 一次裁剪 DELETE；读取 `ORDER BY id DESC LIMIT 20`。裁剪用 `id <= (SELECT id ... OFFSET keep LIMIT 1)`，没有第 keep+1 行时子查询为 NULL，比较结果为 NULL，什么都不删。

**结果**：20 并发 → 20/20。迁移脚本处理了 149 用户 / 4308 条历史，幂等可重跑。

**可迁移的判断标准**：决定"单独建表还是塞 JSONB"的不是数据量，而是**更新模式**——

- 只整体追加、从不局部修改 → 是事件流，应该是行（对话、事件、日志）
- 会被反复改某几个字段 → 适合 JSONB（用户档案、偏好设置）

## 4. 设计复盘问题

### 数据库

1. **为什么选 PG 不选 MySQL？**
   JSONB 可建 GIN 索引、原生数组类型、RLS 成熟、扩展生态（pgvector 做向量检索）更顺。
   MySQL 8 的 JSON 也能用，但索引表达力和 RLS 支持弱。

2. **JSONB 和 JSON 区别？**
   JSONB 存二进制、去重 key、可索引、写入稍慢；JSON 存原文、保序、不可索引。
   查询/索引场景一律 JSONB。

3. **GIN 索引什么时候用？`jsonb_path_ops` 有什么不同？**
   适合 `@>`（包含）、`?`（key 存在）这类查询。`jsonb_path_ops` 更小更快，
   但只支持 `@>`，不支持 key-existence 操作符。

4. **多租户三种方案怎么选？**
   独立库（隔离最强、成本最高）、独立 schema（中等）、共享表 + tenant_id（最省、最常用）。
   本项目的量级选共享表 + RLS，把隔离规则下沉到 DB。

5. **RLS 有什么用？为什么会被绕过？**
   见 3.3。要点：superuser / BYPASSRLS / 表 owner（未 FORCE）三类会绕过。

6. **连接池开多大？**
   PG 每个连接是一个后端进程，`max_connections` 有限。经验公式
   `连接数 ≈ CPU核数 × 2 + 有效磁盘数`；更稳的做法是上 PgBouncer 做连接复用。
   池太大反而拖慢（上下文切换 + 内存）。

7. **两个请求同时改同一用户画像会怎样？**
   当前是 last-write-wins（后写覆盖）。要严格可用乐观锁：加 `version` 字段，
   `UPDATE ... WHERE version = ?`，失败重试；或 `SELECT ... FOR UPDATE` 悲观锁。

8. **索引为什么是 `(user_id, event_type, event_time DESC)`？**
   前缀 `user_id` 命中租户过滤，再按类型筛，最后按时间倒序取最新——
   正好覆盖"查某用户某类事件的最新几条"这个主查询，避免额外排序。

9. **迁移怎么做到不中断？**
   标准做法 expand-contract：先建新表/双写 → 回填历史 → 双读校验 → 切读 → 停旧写 → 删旧表。
   本项目是 demo，用一次性幂等脚本 + 抽样校验。

### 缓存

10. **Cache-aside / write-through / write-behind 区别？**
    - Cache-aside：读 miss 回源并回填，写库后失效缓存。简单、最常用。
    - Write-through：写缓存同时写库，一致性好但写延迟高。
    - Write-behind：先写缓存异步刷库，吞吐高但可能丢数据。

11. **穿透 / 击穿 / 雪崩分别是什么？怎么解？**
    - 穿透：查不存在的数据，缓存永远不命中 → 空值缓存 / 布隆过滤器。
    - 击穿：热点 key 过期瞬间大量回源 → 互斥锁 / singleflight / 逻辑过期。
    - 雪崩：大量 key 同时过期或 Redis 挂 → 随机 TTL / 多级缓存 / 熔断降级。

12. **为什么 L1 也要有 TTL？**
    多副本各自持有一份 L1，某个副本写库后只能失效自己的 L1。
    其他副本靠 TTL 收敛（本项目 120s）。更严格要 Redis pub/sub 广播失效。

13. **先删缓存还是先写库？**
    先写库、后删缓存。反过来（先删缓存再写库）在并发下更易产生长期脏数据。
    极端一致性可用"延迟双删"或订阅 binlog（Canal）。

14. **限流为什么用 ZSET 而不是 INCR？**
    INCR 是固定窗口，边界处会突刺（59 秒 100 次 + 61 秒 100 次 = 2 秒 200 次）。
    ZSET 滑动窗口按真实时间窗统计，更平滑；代价是内存和 O(log N) 操作。

15. **Redis 淘汰策略怎么选？**
    纯缓存用 `allkeys-lru`（本项目）；只淘汰带 TTL 的 key 用 `volatile-lru`；
    不允许丢数据用 `noeviction`（写满直接报错，逼你扩容）。

16. **singleflight 在分布式下够吗？**
    不够。它只在单进程内合并。多副本要分布式锁（Redlock/Redis SETNX）
    或"逻辑过期 + 异步刷新"，否则 N 个副本仍会各回源一次。

17. **JWT 黑名单 TTL 怎么定？为什么不全量存？**
    TTL = 该 token 剩余有效期，过期自动清理，内存只与"近期登出的活跃 token"成正比。
    全量存所有 token 会把无状态 JWT 退化成有状态会话。

### 架构

18. **为什么缓存不可用要降级而不是报错？**
    缓存/限流是增强能力，不是业务前置条件。降级后仍能服务（只是变慢、限流变单机），
    比直接 5xx 好。原则：**依赖分级**，核心依赖失败才拒绝服务。

19. **liveness 和 readiness 为什么要分开？**
    liveness 失败会被重启（进程假死）；readiness 失败只摘流量（依赖未就绪）。
    混在一起会导致 PG 抖动时容器被反复重启，放大故障。

20. **怎么证明缓存真的生效了？**
    不靠感觉：`/api/v2/cache/stats` 暴露 hits/misses/hit_rate/evictions/coalesced，
    L2 暴露 keys 和内存。定位缓存问题时可以连续请求两次快照，观察命中率变化。

## 5. 已知局限与下一步

| 局限 | 影响 | 建议做法 |
|---|---|---|
| 画像并发写 last-write-wins | 两个标签页同时改会互相覆盖 | 加 `version` 字段做乐观锁 |
| L1 跨副本无主动失效 | 最坏 120s 脏读 | Redis pub/sub 广播失效 |
| singleflight 仅单机 | 多副本下热点 key 仍会各回源一次 | 分布式锁或逻辑过期 |
| `health_events` 未分区 | 数据量大后索引膨胀、查询变慢 | 按 `event_time` 月分区 |
| 时间字段用 TEXT | 丢失 PG 时间运算 | 新表用 TIMESTAMPTZ，加表达式索引 |
| 未做读写分离 | 读多场景主库压力大 | 云上挂只读副本 + 只读连接串 |
| 营养/睡眠附件仍是文件 | 多副本不共享 | 上 COS，DB 只存对象 key |
