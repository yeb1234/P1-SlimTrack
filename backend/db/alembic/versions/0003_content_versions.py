"""Global, versioned prompt/copy storage.

Revision ID: 0003_content_versions
Revises: 0002_audit_action
Create Date: 2026-12-01

Prompts are operational content, not code constants: changing one should not
require a container rebuild, and rolling back a bad prompt should be a database
operation, not a git revert. This table keeps every version immutable and uses
a partial unique index to guarantee at most one active version per kind/key.

`content` is TEXT rather than JSONB because prompts are Markdown and the loader
needs the exact bytes; JSON payloads (future copy bundles) are still representable
as text and can be parsed by the caller.
"""

from alembic import op


revision = "0003_content_versions"
down_revision = "0002_audit_action"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS content_versions (
            id           BIGSERIAL PRIMARY KEY,
            kind         TEXT NOT NULL,
            content_key  TEXT NOT NULL,
            version      INTEGER NOT NULL CHECK (version > 0),
            content      TEXT NOT NULL,
            checksum     TEXT NOT NULL,
            status       TEXT NOT NULL DEFAULT 'draft'
                         CHECK (status IN ('draft', 'active', 'archived')),
            metadata     JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_by   TEXT NOT NULL DEFAULT 'system',
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            activated_at TIMESTAMPTZ,
            UNIQUE (kind, content_key, version)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_content_versions_lookup
        ON content_versions (kind, content_key, version DESC)
        """
    )
    # The active version is the one read on every request. The partial index
    # makes "which prompt is live" a single-row lookup and prevents two active
    # versions for the same key even if two operators publish concurrently.
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_content_versions_active
        ON content_versions (kind, content_key)
        WHERE status = 'active'
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS content_versions")
