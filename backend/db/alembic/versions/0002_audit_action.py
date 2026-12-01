"""为跨租户运维查询给 tenant_audit.action 建索引。

Revision ID: 0002_audit_action
Revises: 0001_baseline
Create Date: 2026-11-16

“把过去一小时所有配额拒绝记录找出来”要跨租户按 action 过滤。
已有的 (user_id, at DESC) 索引服务不了——user_id 是前导列。

这类变更正是旧的 IF NOT EXISTS 方案表达不了的：需要一条新语句，而不是
新列。downgrade 会把它删掉，这也是要有迁移框架的全部理由。
"""

from alembic import op

revision = "0002_audit_action"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_audit_action ON tenant_audit (action, at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_audit_action")
