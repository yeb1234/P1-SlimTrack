# SlimTrack 腾讯云上线方案（面试 Demo 级）

本文给出一套可讲、可落地的多用户健康助手上线方案，覆盖计算、网关、密钥、数据持久化与监控。目标是**面试能讲清每一层的取舍**，而不是堆砌运维复杂度。

---

## 1. 架构总览

```
用户浏览器
   │ HTTPS
   ▼
[CLB 负载均衡]  ← TLS 终止、健康检查 /health、可挂 WAF
   │ 内网 HTTP
   ▼
[CVM / TKE]  ← Nginx 网关容器 + FastAPI 应用容器（无状态，可多副本）
   │
   ├─ [云数据库 PostgreSQL]  ← 业务主存储：画像 / 事件 / 账号（JSONB + GIN + RLS）
   └─ [云数据库 Redis]       ← L2 缓存 / 分布式限流 / Token 登出黑名单
        ↑ 生产用云托管；本机 demo 由 docker compose 自带 pg + redis 服务
```

存储层要点：

- 应用连接用**非超管最小权限角色**（`slimtrack_app`），DDL 才用 owner —— 否则 RLS 会被绕过
- `FORCE ROW LEVEL SECURITY` 必须开启，表 owner 默认不受 RLS 约束
- 缓存 key 全部带 `user_id` 前缀，与 PG 的 RLS 形成双层隔离

## 2. 两种部署形态（按预算选）

### 方案 A：单机 CVM + Docker Compose（推荐 demo，成本低）

- 一台 2核4G CVM（约 ¥60–100/月，新用户更便宜）
- 安全组：只放 80/443，SSH 改非 22 端口并限制来源 IP
- `docker compose up -d` 一键起应用 + Nginx 网关

### 方案 B：TKE 容器服务（更接近生产，讲弹性）

- TKE 托管集群 + Deployment（2 副本）+ Service
- CLB 直接接 Service，HPA 按 CPU 扩缩
- 数据换用云数据库 / COS，本地文件改为对象存储（见第 6 节）

## 3. 上线步骤（方案 A）

```bash
# 1) 安装 Docker + Compose（腾讯云 CVM Ubuntu）
curl -fsSL https://get.docker.com | sh

# 2) 拉取代码
git clone <your-repo> && cd P1D

# 3) 写生产环境变量（切勿提交）
cat > .env <<'EOF'
LLM_API_KEY=<your_key>
LLM_BASE_URL=https://discovery-api.intern-ai.org.cn/v1
LLM_MODEL=deepseek-v4.1-flash-1017
ENABLE_THINKING=false
REASONING_EFFORT=low
JWT_SECRET=<openssl rand -hex 32>
CORS_ALLOW_ORIGINS=https://your-domain.com
EOF

# 4) 启动（含 Nginx 网关）
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

域名解析到 CVM 公网 IP，在 CLB 或 Nginx 上配置证书即可（可用腾讯云免费 SSL）。

## 4. 密钥与配置管理

| 项 | 做法 | 面试要点 |
|---|---|---|
| LLM API key | `.env` 注入，不入 git | 泄露 key 是最常见事故 |
| JWT secret | 随机 64 位 hex，生产必改 | 弱密钥可伪造任意用户 token |
| CORS | 显式域名白名单 | `*` + credentials 是危险组合 |
| 数据库口令 | 云上用环境变量/密钥管理 | 不要写死在代码 |

生产更进一步：用腾讯云「凭据管理系统 SSM」或 K8s Secret 替代明文 `.env`。

## 5. 网关与安全清单

已在代码中落地：

- JWT 鉴权，`user_id` 从 token 派生，不信任客户端传参（防越权/水平越权）
- PBKDF2 + 每用户随机 salt 存密码（慢哈希防彩虹表）
- Nginx + 应用层双层限流（登录接口更严格，防爆破）
- 请求体大小限制、安全响应头、隐藏版本号
- Pydantic 输入校验（长度、类型）
- 结构化审计日志（注册/登录）

生产建议补充：

- CLB 挂 WAF，防 SQLi / XSS / CC
- 全链路 HTTPS + HSTS
- fail2ban / 云防火墙阻断恶意 IP
- token 刷新机制与登出黑名单（当前 access token 有效期 24h）

## 6. 数据与多副本（已落地，不再是"待改造"）

原来的两个障碍已解决，应用现在是无状态的：

| 原问题 | 现状 |
|---|---|
| 本地文件不共享 | 业务数据全部入 PostgreSQL，多副本连同一库 |
| SQLite 库级写锁 | 换 PG 行级锁 + MVCC，并发写不互斥 |
| 进程内限流计数多副本放大 | 换 Redis ZSET 滑动窗口，配额全局一致 |
| Agent/画像缓存各副本不一致 | L1 本地 + L2 Redis 共享，写库后两级失效 |

上云时只需把自建容器换成云托管，连接串通过环境变量注入：

```bash
DATABASE_URL=postgresql://<app_user>:<pwd>@<pg-host>:5432/slimtrack
DATABASE_ADMIN_URL=postgresql://<owner>:<pwd>@<pg-host>:5432/slimtrack
REDIS_URL=redis://:<pwd>@<redis-host>:6379/0
```

扩容路径：`docker compose up --scale slimtrack-mcp=3` 验证本机多副本（Nginx upstream 轮询），
生产用 TKE Deployment + HPA + CLB。

仍待补齐：文件类数据（营养/睡眠附件）上 COS、数据库主从与只读副本、PITR 备份策略。

## 7. 监控与运维

- `/health` 给 CLB / K8s 做 liveness；`/ready` 做 readiness（会检查 PG 与 Redis，并报告 `rls_enforced`）
- `/api/v2/cache/stats` 暴露缓存命中率、singleflight 合并次数、L2 key 数
- 应用日志输出到 stdout，用 CLS（腾讯云日志服务）采集
- 关键指标：QPS、P95 延迟、**缓存命中率**、**PG 连接池等待**、LLM 调用失败率、限流触发次数
- 告警：LLM 连续失败、PG 连接耗尽、Redis 内存逼近 maxmemory、5xx 比例

## 8. 成本估算（demo）

| 资源 | 规格 | 月成本（约） |
|---|---|---|
| CVM | 2核4G | ¥60–100 |
| 云数据库 PostgreSQL | 基础版 1核2G（或 TDSQL-C Serverless 按量） | ¥100–200 |
| 云数据库 Redis | 标准版 256MB | ¥50–100 |
| CLB | 共享型 | ¥0–20 |
| SSL 证书 | 免费版 | ¥0 |
| 域名 | .com | ¥10 |
| LLM API | 按量 | demo 量级可忽略 |

> 省钱做法：demo 阶段把 PG/Redis 也放在同一台 CVM 的 compose 里（当前默认可行），
> 成本压到 ¥60–100/月；真正对外提供服务再切云托管，避免单机故障导致数据不可用。

---

**一句话总结（面试口径）**：应用无状态，数据放 PostgreSQL（JSONB + RLS + 最小权限角色），
缓存与限流放 Redis（L1 本地 + L2 共享 + singleflight 防击穿），密钥全走环境变量；
单机用 CVM + Compose 起步，要弹性就把 PG/Redis 切云托管、应用交给 TKE 扩副本。
