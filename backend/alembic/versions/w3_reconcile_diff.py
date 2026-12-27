"""w3_reconcile_diff：支付对账差异单表（W3-5）

Revision ID: w3_reconcile_diff
Revises: w2_session_meta
Create Date: 2026-12-27

三方对账文件导入后的差异记录（missing_local / amount_mismatch /
status_mismatch），人工核销（resolve/ignore）并审计留痕。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "w3_reconcile_diff"
down_revision = "w2_session_meta"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mall_reconcile_diff",
        sa.Column("id", mysql.BIGINT(), primary_key=True, autoincrement=True),
        sa.Column("channel", sa.String(32), nullable=False, server_default=""),
        sa.Column("txn_id", sa.String(128), nullable=False, server_default=""),
        sa.Column("order_no", sa.String(64), nullable=False, server_default=""),
        sa.Column("amount_channel", mysql.DECIMAL(12, 2), nullable=False),
        sa.Column("amount_local", mysql.DECIMAL(12, 2), nullable=True),
        sa.Column("diff_type", sa.String(32), nullable=False, server_default=""),
        sa.Column("detail", sa.String(255), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("note", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("resolved_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("resolved_by", sa.String(64), nullable=False, server_default=""),
    )
    op.create_index("ix_mall_reconcile_diff_channel", "mall_reconcile_diff", ["channel"])
    op.create_index("ix_mall_reconcile_diff_txn_id", "mall_reconcile_diff", ["txn_id"])
    op.create_index("ix_mall_reconcile_diff_order_no", "mall_reconcile_diff", ["order_no"])
    op.create_index("ix_mall_reconcile_diff_diff_type", "mall_reconcile_diff", ["diff_type"])
    op.create_index("ix_mall_reconcile_diff_status", "mall_reconcile_diff", ["status"])


def downgrade() -> None:
    op.drop_table("mall_reconcile_diff")
