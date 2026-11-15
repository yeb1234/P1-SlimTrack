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
[CVM / TKE]  ← Nginx 网关容器 + FastAPI 应用容器
   │
   ├─ SQLite 用户库（auth_db）
   └─ 用户数据文件（profiles / events / nutrition / sleep）
        ↑ Docker named volume 持久化
```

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

## 6. 数据与多副本的取舍（关键考点）

当前用SQLite + 本地文件，单机部署没问题。但要横向扩容（多副本）会有两个问题：

1. **本地文件不共享**：多个副本各自一份 profiles，数据不一致
2. **SQLite 文件锁**：多进程写入竞争

解决路径（面试这样讲）：

- 用户库 → 云数据库 MySQL/PostgreSQL（TencentDB）
- 健康数据文件 → 对象存储 COS，或结构化后入关系库
- 限流计数 → Redis（当前是进程内，多副本失效）
- 会话/Agent 缓存 → Redis

这样应用变成无状态，可任意扩缩副本。

## 7. 监控与运维

- `/health` 健康检查供 CLB 探活
- 应用日志输出到 stdout，用 CLS（腾讯云日志服务）采集
- 关键指标：QPS、P95 延迟、LLM 调用失败率、限流触发次数
- 告警：LLM 连续失败、磁盘占用、5xx 比例

## 8. 成本估算（demo）

| 资源 | 规格 | 月成本（约） |
|---|---|---|
| CVM | 2核4G | ¥60–100 |
| CLB | 共享型 | ¥0–20 |
| SSL 证书 | 免费版 | ¥0 |
| 域名 | .com | ¥10 |
| LLM API | 按量 | demo 量级可忽略 |

---

**一句话总结（面试口径）**：单机用 CVM + Compose 快速验证，网关做限流与安全头，密钥全走环境变量，数据靠 volume 持久化；要扩展性就把用户库迁云数据库、文件迁 COS、限流迁 Redis，应用无状态后交给 TKE 弹性伸缩。
