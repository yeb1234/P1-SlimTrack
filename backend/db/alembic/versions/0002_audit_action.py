"""Index tenant_audit.action for cross-tenant operational queries.

Revision ID: 0002_audit_action
Revises: 0001_baseline
Create Date: 2026-11-16

"Show me every quota rejection in the last hour" filters by action across all
tenants. The existing (user_id, at DESC) index cannot serve it — user_id is the
leading column.

This is the kind of change the old IF NOT EXISTS approach could not express: it
needed a new statement, not a new column. downgrade drops it, which is the whole
reason for having a migration framework.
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
