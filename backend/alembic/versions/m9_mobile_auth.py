"""m9_mobile_auth：用户 App 刷新令牌表

Revision ID: m9_mobile_auth
Revises: m8_mall_platform
Create Date: 2027-01-01

移动端刷新令牌按 family 轮换，库里仅存带服务端 pepper 的 HMAC-SHA256 摘要。
访问令牌仍是短期 Redis 会话，不落库。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "m9_mobile_auth"
down_revision = "m8_mall_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mobile_refresh_tokens",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("device_id", sa.String(64), nullable=False),
        sa.Column("family_id", sa.String(64), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("family_expires_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("rotated_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("revoked_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("replaced_by_id", sa.String(64), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_mobile_refresh_tokens_token_hash"),
    )
    op.create_index("ix_mobile_refresh_tokens_account_id", "mobile_refresh_tokens", ["account_id"])
    op.create_index("ix_mobile_refresh_tokens_device_id", "mobile_refresh_tokens", ["device_id"])
    op.create_index("ix_mobile_refresh_tokens_family_id", "mobile_refresh_tokens", ["family_id"])


def downgrade() -> None:
    op.drop_table("mobile_refresh_tokens")
