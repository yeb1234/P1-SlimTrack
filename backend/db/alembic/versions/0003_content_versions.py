"""全局、版本化的提示词/文案存储。

Revision ID: 0003_content_versions
Revises: 0002_audit_action
Create Date: 2026-12-01

提示词是运营内容，不是代码常量：改一条不该触发容器重建，回滚一条坏提示词
应该是数据库操作，而不是 git revert。这张表让每个版本不可变，并用部分唯一
索引保证每个 kind/key 最多只有一个 active 版本。

`content` 用 TEXT 而不是 JSONB，因为提示词是 Markdown，加载器需要精确字节；
JSON 载荷（未来的文案包）仍可表示为文本，由调用方自行解析。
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
    # active 版本是每个请求都会读的版本。部分唯一索引让
    #“当前生效的是哪条提示词”变成单行查找，并防止同一 key 出现两个
    # active 版本，即使两个运营同时发布也一样。
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_content_versions_active
        ON content_versions (kind, content_key)
        WHERE status = 'active'
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS content_versions")
