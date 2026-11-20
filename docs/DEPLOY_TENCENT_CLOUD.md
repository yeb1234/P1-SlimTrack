# 未来云版本方案（尚未执行）

> **状态声明（最高优先级）**：本文是 SlimTrack **未来上云的方案设想，尚未执行**。
> 当前交付物只是**局域网 demo**：五端口在本机与局域网可达，未做公网暴露。
> **本次只做文档准备，未对腾讯云（或任何云端）做任何变更**——不上传镜像/代码、不部署、不调云 API、不改安全组 / CLB / DNS、未申请任何云凭据。文中出现的 CVM / TKE / CLB / COS / CLS / SSM 等都是未来可选组件，不是已开通资源。

## 1. 当前局域网 demo 口径（现状）

- 入口：`http://<局域网IP>:12301`，由 `slimtrack-web`（nginx）提供静态页面并同源转发到 API；页面不生跨域，不需要 CORS。
- 五端口本机/局域网可达（demo 授权，`0.0.0.0` 发布）：`12301` web、`12401` API、`12501` PostgreSQL、`12601` Redis、`12701` 监控只读探针。
- 访问控制在应用层与凭据层：API 走 JWT / admin token；PG 强口令（superuser 与应用角色分别强口令）；Redis `requirepass`；探针只读 `GET/HEAD` 的 `/health`、`/ready`、`/metrics`，不转发管理写接口。
- 这套五端口全开放**仅用于 demo，不要用于生产**。完整端口表、信任域分层与越权预期结果见 [PORTS_AND_TRUST_DOMAIN.md](PORTS_AND_TRUST_DOMAIN.md)。

## 2. 未来若上云，拓扑会怎么变（设想，未执行）

### 2.1 网络与端口收回

demo 为调试方便把数据端口也发布到了宿主；未来云版本必须回到网络隔离口径：

| 端口 | demo（现状，局域网） | 未来云版本（设想） |
|---|---|---|
| `12301` web | 本机/局域网可达 | 唯一对外入口，安全组放行；TLS 终止在 CLB / Nginx |
| `12401` API | 本机/局域网可达 | 默认不单独对外；如需独立调试，经 VPN / 内网或临时白名单访问，业务仍走 `12301` 同源转发 |
| `12501` PostgreSQL | 本机/局域网可达，强口令 | **收回私有网络**，不发布公网端口；应用经内网连接，或换云数据库 PG |
| `12601` Redis | 本机/局域网可达，`requirepass` | **收回私有网络**，不发布公网端口；或换云数据库 Redis |
| `12701` 监控探针 | 本机/局域网可达，只读 | **收回内网**，仅监控系统 / 本机拉取 `/health`、`/ready`、`/metrics` |

### 2.2 部署形态设想（按预算二选一，均未落地）

- **方案 A：单机 CVM + Docker Compose（低成本起步设想）**
  - 一台 2核4G CVM 起步；应用无状态，可多副本前置 Nginx。
  - 运维走 SSH：代码经 `git clone` 或 `docker save` 打包上传，远端 `docker compose up -d --build`；具体命令待真正上云时再按当时环境编写，本文不提供可照做的上线流程。
- **方案 B：TKE 容器服务（弹性设想）**
  - TKE Deployment（多副本）+ Service，CLB 接 Service，HPA 按 CPU 扩缩；数据换云托管 PG / Redis，本地文件改对象存储（COS）。

### 2.3 安全组口径（两版对照）

- **demo / 局域网现状**：按演示授权，`12301` / `12401` / `12501` / `12601` / `12701` 在局域网内可达；这是放开项，不代表网络隔离已实现。
- **生产 / 未来云版本**：安全组**只放 `12301`**（必要时单独评估 `12401`）；`12501` / `12601` / `12701` 全部收回，不对外；SSH 改非 22 端口并限制来源 IP；数据层只走内网或 SSH 隧道。

### 2.4 健康检查与探针

- 探活使用探针 / API 的只读端点：`/health`（liveness，进程存活不查依赖）、`/ready`（readiness，检查 PG / Redis 并报告 `rls_enforced`）。
- 未来云环境中，CLB / K8s 探针从内网拉取这些端点；`12701` 本身不对外暴露。
- `/metrics` 仅供内网监控采集；管理写接口（`/api/v2/admin/*`）不经过探针转发。

### 2.5 数据卷、备份与连接串

- **现状（compose 本地卷）**：PG 数据卷 `slimtrack_mcp_pgdata`；营养 / 睡眠附件卷 `slimtrack_mcp_nutrition`、`slimtrack_mcp_sleep`；日志挂载 `./logs`；手工 SQL 备份落在 `backups/`（已 gitignore）。
- **未来云版本设想**：PG / Redis 切云托管实例，附件上传 COS，库做主从 / 只读副本与 PITR 备份；连接串通过环境变量或凭据管理注入，不写进代码：

  ```bash
  DATABASE_URL=postgresql://<app_user>:<pwd>@<pg-host>:5432/slimtrack
  DATABASE_ADMIN_URL=postgresql://<owner>:<pwd>@<pg-host>:5432/slimtrack
  REDIS_URL=redis://:<pwd>@<redis-host>:6379/0
  ```

- 生产凭据：`JWT_SECRET`、LLM key、DB / Redis 口令轮换为强随机值，走凭据管理系统（SSM）或 K8s Secret，不入 git。

### 2.6 成本估算（设想数字，未发生实际采购）

| 资源 | 设想规格 | 月成本（约，仅测算） |
|---|---|---|
| CVM | 2核4G | ¥60–100 |
| 云数据库 PostgreSQL | 基础版 1核2G（或 Serverless 按量） | ¥100–200 |
| 云数据库 Redis | 标准版 256MB | ¥50–100 |
| CLB | 共享型 | ¥0–20 |
| SSL 证书 | 免费版 | ¥0 |
| 域名 | .com | ¥10 |
| LLM API | 按量 | demo 量级可忽略 |

> 上表是面试/方案阶段的量级测算，不构成采购承诺；真正上云时以当时官方报价为准。

## 3. 未来上云前仍待补齐的事项

- 文件类数据（营养 / 睡眠附件）上 COS，数据库主从与只读副本、PITR 备份策略落地。
- 日志集中化：stdout 接 CLS / Loki，用 `request_id` 串起 HTTP → MCP → LLM 三段。
- token 刷新机制、熔断器与按租户的 LLM 配额治理。
- 域名、证书、WAF 与 HTTPS / HSTS 配置（未来公网接入时再做）。

## 4. 本次明确未做的事

- 未上传任何代码 / 镜像到云端，未执行远端部署。
- 未创建或修改任何安全组、CLB、监听器、DNS 解析、证书或云数据库 / Redis 实例。
- 未申请或配置任何云凭据、API 密钥到云端。
- 未对现有腾讯云（或其它云）资源做读以外的操作；本文所有云产品描述均为未来方案设想。
