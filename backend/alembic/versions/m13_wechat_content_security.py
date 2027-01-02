"""m13_wechat_content_security：微信内容安全检查记录

Revision ID: m13_wechat_content_security
Revises: m12_privacy_consent
Create Date: 2027-01-02
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "m13_wechat_content_security"
down_revision = "m12_privacy_consent"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("mall_content_security_check"):
        return
    op.create_table(
        "mall_content_security_check",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("business_type", sa.String(32), nullable=False, server_default=""),
        sa.Column("business_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("media_type", sa.String(8), nullable=False, server_default="text"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("suggestion", sa.String(16), nullable=False, server_default=""),
        sa.Column("label", sa.String(32), nullable=False, server_default=""),
        sa.Column("trace_id", sa.String(128), nullable=True),
        sa.Column("content_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("error", sa.String(255), nullable=False, server_default=""),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider_payload", sa.JSON(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("resolved_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trace_id", name="uq_mall_content_security_trace_id"),
    )
    op.create_index("ix_mall_content_security_check_account_id", "mall_content_security_check", ["account_id"])
    op.create_index("ix_mall_content_security_check_business_type", "mall_content_security_check", ["business_type"])
    op.create_index("ix_mall_content_security_check_status", "mall_content_security_check", ["status"])
    op.create_index("ix_mall_content_security_check_content_hash", "mall_content_security_check", ["content_hash"])
    op.create_index(
        "ix_mall_content_security_business",
        "mall_content_security_check",
        ["business_type", "business_id"],
    )


def downgrade() -> None:
    if not _has_table("mall_content_security_check"):
        return
    op.drop_index("ix_mall_content_security_business", table_name="mall_content_security_check")
    op.drop_index("ix_mall_content_security_check_content_hash", table_name="mall_content_security_check")
    op.drop_index("ix_mall_content_security_check_status", table_name="mall_content_security_check")
    op.drop_index("ix_mall_content_security_check_business_type", table_name="mall_content_security_check")
    op.drop_index("ix_mall_content_security_check_account_id", table_name="mall_content_security_check")
    op.drop_table("mall_content_security_check")
