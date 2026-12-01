# 数据库迁移

权威来源：`backend/db/alembic/versions/`。启动时自动执行，不需要部署步骤。

## 为什么加

之前的做法是把 DDL 拼在 `SCHEMA` 字符串里，靠 `IF NOT EXISTS` 幂等执行。它能做两件事：建表、加列。

做不到三件事：

| 做不了 | 后果 |
|---|---|
| 改列类型 | `event_time` 想从 TEXT 换成 TIMESTAMPTZ，没有路径 |
| 删列 / 删索引 | 只能加不能减，历史包袱永久堆积 |
| 回滚 | 发版出问题，没有 `downgrade` 可退回 |

Alembic 解决的是这三件，代价是多一个依赖（SQLAlchemy 作为引擎适配层，不引入 ORM）。

## 结构

```text
backend/db/
  alembic.ini              # 配置（纯 ASCII，见下方"编码"）
  alembic/
    env.py                 # 从 DATABASE_ADMIN_URL 读连接串
    script.py.mako         # 新迁移的模板
    versions/
      0001_baseline.py     # 引入前的 schema，原样冻结
      0002_audit_action.py # 第一个真实变更
      0003_content_versions.py # 提示词/话术版本表
  migrations.py            # 启动时执行入口（advisory lock + 重试）
```

## 加一个迁移

```bash
cd backend/db
alembic revision -m "add email to app_users"   # 手写内容
# 或
alembic revision --autogenerate -m "..."        # 本项目没有 ORM 模型，autogenerate 用不上
```

手写内容，两种写法都可以：

```python
def upgrade() -> None:
    # 原生 SQL：现有代码全是 SQL，保持一致
    op.execute("ALTER TABLE app_users ADD COLUMN email TEXT")

def downgrade() -> None:
    op.execute("ALTER TABLE app_users DROP COLUMN email")
```

```python
def upgrade() -> None:
    # 或者用 Alembic 的 schema API（跨库时更稳）
    op.add_column("app_users", sa.Column("email", sa.Text(), nullable=True))
```

**downgrade 必须写。** 只有 upgrade 的迁移等于没有回滚路径。

## 应用迁移

不需要手动执行——`backend/db/migrations.py` 在 `PostgresStorage.__init__` 里被调用：

```python
upgrade_to_head(admin_dsn)   # 带 pg_advisory_lock，多 worker 串行
```

手动检查状态：

```bash
docker exec slimtrack-mcp alembic -c backend/db/alembic.ini current
docker exec slimtrack-mcp alembic -c backend/db/alembic.ini history
```

回滚（谨慎，会丢数据）：

```bash
docker exec slimtrack-mcp alembic -c backend/db/alembic.ini downgrade -1
```

## 提示词/话术版本

`0003_content_versions` 建了全局的 `content_versions` 表。提示词不再只存在于
Python 字符串里，文件在 `content/prompts/`，数据库保存每个版本的不可变副本：

- `kind + content_key + version` 唯一；
- 同一 key 只能有一个 `active`（部分唯一索引）；
- 应用只读 active，发布/回滚用 `python scripts/contentctl.py`；
- 文件是审阅源，数据库是运行时源；数据库不可用时回退到文件。

完整操作见 `content/README.md`。

## 编码：ini 必须是纯 ASCII

`alembic.ini` 不能有中文注释。原因：Alembic 用**系统 locale** 读取配置文件，中文 Windows 是 GBK，遇到 UTF-8 中文直接崩：

```
UnicodeDecodeError: 'gbk' codec can't decode byte 0x94
```

这个问题在容器里（UTF-8 locale）不会出现，只在宿主机 Windows 上炸。所以：

- `alembic.ini`：纯 ASCII
- 迁移文件（`.py`）：中文随便写，Python 默认 UTF-8

## 已知限制

| 限制 | 说明 |
|---|---|
| baseline 不支持 downgrade | 它是初始 schema，回滚等于删库。重建数据库代替 |
| 无 autogenerate | 没有 ORM 模型，改表靠手写 |
| 迁移在应用启动时跑 | 好处是没有遗漏的部署步骤；坏处是迁移失败会阻止启动（这是有意的：带着旧 schema 跑更危险） |
