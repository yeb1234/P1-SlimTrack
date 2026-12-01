# P1 切共享 PostgreSQL / Redis（同机同底座）

目标：P1 SlimTrack 与 P2 Lite 在同一台机器上跑，共用 P2 仓库 `infra/docker-compose.shared.yml` 里的
`shared-postgres`（`db_p1` / `u_p1`）与 `shared-redis`（DB 0）。P1 自带的 `postgres` / `redis`
保留在原 `docker-compose.yml` 里，随时可以回滚。

## 前置条件

1. P2 仓库已经起过共享底座，并且 `db_p1` / `u_p1` / `slimtrack_app` 已创建：
   ```bash
   cd <P2 仓库>
   docker compose --env-file infra/shared/.env -f infra/docker-compose.shared.yml up -d
   ```
2. P2 的 `infra/shared/.env` 里 `P1_DB_PASSWORD`、`P1_APP_PASSWORD`、`SHARED_REDIS_PASSWORD`
   已经填好。P1 侧 `infra/shared/init-shared-databases.sh` 会给 `slimtrack_app` 授予
   `db_p1` 的 CRUD 与 `u_p1` 的默认权限。
3. P1 的 `.env` 已按原方式填好 `LLM_API_KEY`、`JWT_SECRET` 等应用配置。

## 口令对齐

复制 P1 的 `deploy/compose/docker-compose.shared.yml` 模板：

```bash
cp .env.shared.example .env.shared
```

| P1 `.env.shared` | 必须等于 P2 `infra/shared/.env` |
|---|---|
| `P1_DB_PASSWORD` | `P1_DB_PASSWORD` |
| `P1_APP_PASSWORD` | `P1_APP_PASSWORD` |
| `SHARED_REDIS_PASSWORD` | `SHARED_REDIS_PASSWORD` |

`SHARED_NETWORK` 默认 `p2-shared`，与 P2 共享 compose 一致。

## 切换

```bash
# 1. 停旧栈；只删容器，不删 p1d_slimtrack_mcp_pgdata 卷
docker compose -f docker-compose.yml down

# 2. 用共享底座起 P1（不再起自己的 PG / Redis）
docker compose --project-directory . --env-file .env.shared -f deploy/compose/docker-compose.shared.yml up -d --build

# 3. 验证
curl -fsS http://127.0.0.1:12401/ready
```

`/ready` 应返回 `status=ready`，并且：

- `storage.db_user=slimtrack_app`
- `storage.superuser=false`
- `storage.rls_enforced=true`
- `cache.l2.level=L2-redis`、`redis_roles.l2=connected`

## 数据迁移

切共享库的当时，P1 的 `slimtrack` 库业务表为空（8 张）；当前库已含 demo/运行数据和 `content_versions`，切换前必须先导出，不能假定为空。若之后有真实数据，先导出再还原，不要在切换后才想起来：

```bash
# 旧库导出（不含角色/属主，避免把 slimtrack 角色带进共享库）
docker exec slimtrack-pg pg_dump -U slimtrack -d slimtrack \
  --no-owner --no-privileges > p1-before-shared.sql

# 导入 db_p1；用 u_p1 连接，表会归 u_p1 所有
docker exec -i shared-postgres psql -U u_p1 -d db_p1 < p1-before-shared.sql

# 重新授予 slimtrack_app 权限
docker exec -e P1_APP_PASSWORD=<P1_APP_PASSWORD> shared-postgres \
  bash /docker-entrypoint-initdb.d/10-shared-databases.sh
```

## 回滚

```bash
docker compose --project-directory . --env-file .env.shared -f deploy/compose/docker-compose.shared.yml down
docker compose -f docker-compose.yml up -d
```

旧 `p1d_slimtrack_mcp_pgdata` 卷没有被删除，回滚后数据还在。

## 代码兼容说明

P1 的 `backend/db/storage/postgres.py` 原先在 bootstrap 时无条件执行
`ALTER ROLE slimtrack_app ... NOSUPERUSER ...`。共享库的 `DATABASE_ADMIN_URL` 是
`u_p1`（owner，非 superuser），没有权限改角色的 SUPERUSER 属性，启动会报
`permission denied to alter role`，`/ready` 随后 500。

已做最小兼容：角色已存在且当前 admin 不是 superuser 时，跳过 `ALTER ROLE`，
保留共享初始化脚本预建的 `slimtrack_app` 口令与属性；本地单库（admin 是 superuser）
行为不变。因此共享初始化必须先跑过，不能把空库直接交给 P1 bootstrap 去建角色。

已在 `db_p1` 空库上实跑通过：P1 `/ready` 返回 `rls_enforced=true`，
`backend/tests/db/test_migrations.py` 8 项与 `backend/tests/db/test_postgres.py` 10 项 PG / RLS 检查全部通过；
P1 原本地库也做了同版本回归，`/ready` 仍为 200。
