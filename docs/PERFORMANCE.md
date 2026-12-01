# 性能测量与优化

> 全部数字来自本机实测（Windows + Docker Desktop，单机 PG/Redis/应用同宿主），
> 目的是找出量级问题，不是给云端做容量承诺。

## 测量环境

| | |
|---|---|
| 应用 | FastAPI + uvicorn，单容器 |
| 数据 | PostgreSQL 16（容器）、Redis 7（容器） |
| 测试机 | Windows，Docker Desktop |
| 压测工具 | Python `ThreadPoolExecutor` + `urllib`（客户端与服务端同机，会与自身争抢 CPU） |

最后一条要注意：**压测客户端和服务端在同一台机器**，所以下文的吞吐是下限，
真实客户端在另一台机器时会更高。

---

## 1. 端点延迟

对测量时 21 个无需鉴权、无副作用的 GET 端点各打 5 次，取中位数：

| 端点 | p50 | p95 |
|---|---|---|
| `/api/v1/weather` | 4.3ms | 8.1ms |
| `/`（首页 HTML） | 4.1ms | 14.1ms |
| `/api/v1/users/{id}/dietary-preferences` | 3.8ms | 13.5ms |
| `/ready` | 3.6ms | 19.1ms |
| `/api/v1/users/{id}/snapshot` | 3.3ms | 7.0ms |
| `/nutrition-summary` | 3.3ms | 7.5ms |
| `/health` | 2.1ms | 2.3ms |

**结论：没有慢端点。** 21 个端点的 p50 全部低于 5ms。
p95 的毛刺（13–19ms）来自首次访问的缓存未命中和 Python 的 GC，不是查询本身。

---

## 2. 并发与吞吐

同一个端点（`/api/v1/users/{id}/snapshot`），逐步提升并发。
压测期间把限流放宽到 50000/min，避免 429 干扰测量。

### 单 worker（默认）

| 并发 | QPS | p50 | p99 |
|---|---|---|---|
| 20 | 508 | 29ms | 83ms |
| 50 | 607 | 69ms | 126ms |
| 100 | **626** | 144ms | 209ms |

**在 600 QPS 附近饱和**，之后加并发只增加排队时间。

### 4 worker

| 并发 | QPS | p50 | p99 |
|---|---|---|---|
| 20 | 1002 | 8.1ms | 72ms |
| 50 | **1668** | 19ms | 43ms |
| 100 | 1547 | 32ms | 58ms |

**约 2.5 倍吞吐，p99 从 209ms 降到 58ms。**

没有达到 4 倍的原因：四个 worker 共享同一个 PG、同一个 Redis，
客户端也在同一台机器上抢 CPU，且本地 L1 缓存从 1 份变成 4 份（命中率下降）。

### 怎么开

```bash
WEB_CONCURRENCY=4 docker compose up -d
```

---

## 3. 缓存

| 层 | 指标 | 实测 |
|---|---|---|
| Redis（L2） | 命中率 | **94.5%**（5234 命中 / 304 未命中） |
| Redis | 内存占用 | 2 MB / 256 MB 上限 |
| PostgreSQL | 连接数 | 3 / 100（4 worker 时） |

L1（进程内）没有单独暴露命中率，但 L2 的 94.5% 说明绝大多数请求根本没到数据库。

---

## 4. 瓶颈分析

**单 worker 的 600 QPS 上限是 GIL，不是数据库。**

证据：
- 4 worker 时 PG 连接只用到 3 条，CPU 也没打满；
- 吞吐随 worker 数上升；
- 单请求服务时间约 1.6ms（600 QPS ≈ 1 CPU 秒/秒）。

也就是说，瓶颈在 Python 进程本身：JSON 序列化、路由匹配、依赖注入都在 GIL 下串行。

**另一个瓶颈是限流中间件**：每个请求都要往线程池提交一个任务、跑一次 Redis
ZSET 事务（4 条命令）。100 并发时线程池（40）排队，这是 p99 从 83ms 涨到 209ms
的主要原因。

---

## 5. 已经做的优化

| 项 | 前 | 后 | 手法 |
|---|---|---|---|
| 首屏传输 | 550 KB | **~180 KB** | gzip + 去掉外网 CDN + defer |
| 冷启动首个请求 | 311 ms | **15 ms** | lifespan 预热 storage，DDL 不再落在用户请求上 |
| 时间线查询排序 | 额外 Sort | 索引 | 补 `(user_id, event_time DESC)` |
| 限流 429 泛滥 | 120/min | 600/min + 本地粗筛 | 阈值合理化，2× 超限直接拒、不碰 Redis |
| 静态资源缓存 | must-revalidate | stale-while-revalidate | 部署不再阻塞页面加载 |
| 前端请求 | 13/15 无超时 | 全部 15s 超时 | 包装 `window.fetch` |

**另外修了一个比性能更严重的问题**：限流用的是 `request.client.host`，
生产经 Nginx 后所有用户共享一个 IP —— 限流会退化成全站共用一个桶，
审计日志里的 IP 也全是网关。已改为可选的 `X-Forwarded-For` 解析
（`TRUST_PROXY_HEADERS`，默认关闭，因为 XFF 可被客户端伪造）。

---

## 5.5 数据层换成 SQLModel 之后的实测

手写 SQL → SQLModel 之后重新测了一遍（同样的机器、同样的脚本）：

| | 手写 psycopg | SQLModel |
|---|---|---|
| 20 并发 QPS | 508 | **730** |
| snapshot p50 | 3.3ms | **2.9ms** |
| events p50 | 3.3ms | 3.5ms |

**ORM 没有让接口变慢。** 原因：绝大多数读请求命中 L1/L2 缓存，根本不进数据库；
ORM 的开销只出现在冷查询上。

冷查询的单次代价是实测的：同一张表 50 次读，手写 1.33ms/次 vs ORM 2.06ms/次（+55%），
来自行映射和额外的 `set_config` 往返。这个代价落在缓存穿透的那一刻，而不是每个请求。

权衡：55% 的冷读延迟，换掉了手写 SQL 的字段映射和三处实现重复。在缓存命中率 94% 的前提下，
这个交换是划算的——但如果哪天缓存被大规模击穿，它会变成瓶颈。

## 6. 还能做，但没做

| 项 | 收益 | 为什么不现在做 |
|---|---|---|
| 限流改 async Redis | 去掉线程池瓶颈，p99 再降一档 | 要换 `redis.asyncio`，影响 cache/token 全链路 |
| 静态资源内容 hash + 一年 immutable | 二次访问零请求 | 需要引入构建步骤或服务端改写 HTML |
| `app.js` 拆包 | 首屏少传几十 KB | 4500 行混在一起，拆了要重排初始化顺序，风险大于收益 |
| 数据库查询缓存（结果级） | 减少聚合查询重复计算 | 当前 3ms，收益不明显 |
| PgBouncer | 支持更多 worker | 单机 3 条连接，远没到需要 |

---

## 7. 复现方式

```bash
# 全端点扫描
python scripts/bench.py endpoints

# 并发阶梯（临时放宽限流，避免 429 干扰）
RATE_LIMIT_PER_MINUTE=50000 docker compose up -d
python scripts/bench.py concurrency --conc 20,50,100

# 恢复默认
docker compose up -d
```

> 压测脚本见 `scripts/bench.py`。注意 `urllib` 抛出的 `HTTPError` 是 `Exception`
> 的子类——第一次测 4 worker 时把 429 当成"成功"统计，QPS 虚高到 1067。
> 现在脚本会区分状态码。
