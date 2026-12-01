# 端口与信任域说明（PORTS AND TRUST DOMAIN）

> 本文是 SlimTrack（Compose 项目名 `p1d`）现行端口、容器名、网络分层与访问边界的唯一口径。
> 默认部署面向单机或受控内网；不把数据库、缓存和监控端口直接暴露到公网。

## 1. 默认端口表

| 宿主端口 | 服务 | 容器名 | 容器内端口 | 默认绑定 | 用途 |
|---|---|---|---|---|---|
| 12301 | Web 入口（Nginx） | `slimtrack-web` | 80 | `0.0.0.0` | 静态页面、同源转发 API；默认唯一对局域网开放的入口 |
| 12401 | API（FastAPI） | `slimtrack-mcp` | 8001 | `127.0.0.1` | 鉴权与业务接口；供本机调试和同源反代 |
| 12501 | PostgreSQL | `slimtrack-pg` | 5432 | `127.0.0.1` | 业务主存储；仅本机运维调试 |
| 12601 | Redis | `slimtrack-redis` | 6379 | `127.0.0.1` | 缓存、限流、JWT 吊销；仅本机运维调试 |
| 12701 | 监控只读探针 | `slimtrack-monitor` | 80 | `127.0.0.1` | 只读转发 `/health`、`/ready`、`/metrics` |

补充口径：

- **容器内端口不变**：API 固定 `8001`，PostgreSQL `5432`，Redis `6379`；宿主映射只影响本机访问。
- **默认不开放数据端口**：API、PG、Redis 和监控均只绑回环地址。Web 通过容器内网访问 API，不依赖宿主端口。
- **测试栈**：`12491`（测试应用）/ `12591`（测试 PG）/ `12691`（测试 Redis），与业务栈不共用卷、端口和网络别名。
- **同源请求**：前端只从 `12301` 打开，页面请求 `/api/v2/...`、`/chat`、`/profile`、`/sleep-log`、`/nutrition-log` 等相对路径，由 Nginx 转发到 API。

## 2. 信任域分层

容器内分两层网络：

- `edge`：`slimtrack-web`、`slimtrack-mcp`、`slimtrack-monitor`。
- `data`：`slimtrack-mcp`、`slimtrack-pg`、`slimtrack-redis`。

```text
                         本机 / 受控局域网
                                │
                                ▼
┌──────────────────────── edge 网络（入口层）────────────────────────┐
│  slimtrack-web (12301:80)                                           │
│    ├─ 静态资源：SlimTrack.html / SlimTrack_files/*                  │
│    └─ 同源转发：/api/v2/*、/chat、/profile、/sleep-log 等             │
│                         │                                           │
│                         ▼                                           │
│  slimtrack-mcp (127.0.0.1:12401 → 容器 8001)                        │
│    ├─ JWT / admin token 鉴权                                        │
│    └─ 业务、报告、MCP 工具、审计与配额                              │
│                                                                     │
│  slimtrack-monitor (127.0.0.1:12701:80)                              │
│    └─ 只读 /health、/ready、/metrics                                │
└───────────────────────────────┼─────────────────────────────────────┘
                                │ data 私有网桥
                                ▼
┌──────────────────────── data 网络（数据层）─────────────────────────┐
│  slimtrack-pg (127.0.0.1:12501 → 5432)   强口令，应用角色最小权限    │
│  slimtrack-redis (127.0.0.1:12601 → 6379)  requirepass               │
└─────────────────────────────────────────────────────────────────────┘
```

`data` 是隔离私有网桥，但不设置 `internal: true`，因为 Docker Desktop 对 internal 网络上的容器不发布宿主端口，而本机排障仍需要 `12501` / `12601` 回环映射。生产环境应恢复 `internal: true` 并取消这些宿主端口。

## 3. 访问控制

| 层 | 组件 | 控制措施 |
|---|---|---|
| 入口 | `slimtrack-web` | 只提供静态页面和同源转发；不挂载仓库根目录，不暴露 `.env`、日志或备份 |
| 业务 | `slimtrack-mcp` | JWT 派生租户身份；管理接口走独立 token；直连 API 也必须带凭据 |
| 探针 | `slimtrack-monitor` | 只允许 `GET/HEAD` 的 `/health`、`/ready`、`/metrics`，不转发管理写接口 |
| 存储 | `slimtrack-pg` | superuser 与应用角色分离，强口令；应用角色非超级用户，RLS 生效 |
| 缓存 | `slimtrack-redis` | `requirepass` 认证；无密码访问返回 `NOAUTH` |

局域网内的其他主机默认只能访问 `12301`。若要访问 `12401`、`12501`、`12601` 或 `12701`，必须显式修改 compose 绑定并自行承担暴露风险；更推荐 SSH 隧道或容器内 `docker exec`。

## 4. 预期验证结果

以下命令在本机执行；`<IP>` 可替换为 `127.0.0.1`。

```bash
# 1) Web 入口：首页 200，.env 必须 404/403
curl -I http://127.0.0.1:12301/
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:12301/.env

# 2) API：健康检查与就绪检查
curl -s http://127.0.0.1:12401/health
curl -s http://127.0.0.1:12401/ready

# 3) PostgreSQL：容器内可连；无口令的本机连接应失败
docker exec slimtrack-pg pg_isready -U slimtrack -d slimtrack
psql -h 127.0.0.1 -p 12501 -U <pg-user> -d slimtrack -c "select 1"

# 4) Redis：无密码 NOAUTH，带密码 PONG
docker exec slimtrack-redis redis-cli ping
redis-cli -h 127.0.0.1 -p 12601 -a <redis-password> ping

# 5) 监控：只读端点可用，写方法/管理接口被拒
curl -s http://127.0.0.1:12701/health
curl -s http://127.0.0.1:12701/ready
curl -s http://127.0.0.1:12701/metrics
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:12701/api/v2/admin/health
```

| 尝试 | 预期 |
|---|---|
| 局域网访问 `http://<host>:12301/` | 可达 |
| 局域网访问 `12401` / `12501` / `12601` / `12701` | 默认不可达（仅回环绑定） |
| `GET / .env` 经 Web 入口 | `404` / `403` |
| 直连 `12401` 访问 v2 但无 Bearer token | `401` |
| Redis 无密码连接 | `NOAUTH` |
| PostgreSQL 无口令连接 | 认证失败 |
| 对监控探针发 `POST/PUT/DELETE` | `405` |

## 5. 旧端口退役

| 旧宿主端口 | 旧角色 | 现行替代 |
|---|---|---|
| `11111` | 前端 + API 合体单端口 | Web `12301`；API 直连 `12401` |
| `11131` | PostgreSQL | `12501` |
| `11141` | Redis | `12601` |
| `11121` | 测试应用 | `12491` |
| `11171` | 测试 PostgreSQL | `12591` |
| `11181` | 测试 Redis | `12691` |
| `11101` / `11151` | prod overlay 网关 HTTP / HTTPS | 并入 Web `12301`；TLS 终止留待云方案 |

## 6. 生产边界

生产或未来云版本必须：

- 数据层恢复 `internal: true`，不发布 PG、Redis 和探针的宿主端口。
- 安全组只放 Web 入口 `12301`；API 如无独立域名需求，不直接暴露 `12401`。
- PostgreSQL / Redis 只走内网或 SSH 隧道。
- `JWT_SECRET`、LLM key、数据库口令放入部署平台 secret，不进入 Git。
- 探针仅由内网监控系统拉取，不转发任何管理写接口。

云上网络与安全组设想见 [DEPLOY_TENCENT_CLOUD.md](DEPLOY_TENCENT_CLOUD.md)，当前未对云端做变更。
