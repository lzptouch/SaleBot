"""m6_mall_distribution：阶段 4 分销体系与提现渠道扩展。

Revision ID: m6_mall_distribution
Revises: m5_mall_marketing
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "m6_mall_distribution"
down_revision = "m5_mall_marketing"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
    ]


def upgrade() -> None:
    op.add_column("mall_withdraw_request", sa.Column("payment_no", sa.String(128), nullable=False, server_default=""))
    op.add_column("mall_withdraw_request", sa.Column("voucher_url", sa.String(512), nullable=False, server_default=""))
    op.add_column("mall_withdraw_request", sa.Column("payout_attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("mall_withdraw_request", sa.Column("last_error", sa.String(255), nullable=False, server_default=""))
    op.add_column("mall_withdraw_request", sa.Column("withdraw_account_id", sa.String(64), nullable=False, server_default=""))

    op.create_table(
        "mall_distribution_level",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("ratio", mysql.DECIMAL(5, 4), nullable=False, server_default="0.0500"),
        sa.Column("condition_type", sa.String(16), nullable=False, server_default="none"),
        sa.Column("condition_value", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
        sa.UniqueConstraint("level", name="uq_mall_distribution_level_level"),
    )
    op.create_index("ix_mall_distribution_level_status", "mall_distribution_level", ["status"])

    op.create_table(
        "mall_distribution_member",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("level_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("is_distribution", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("is_frozen", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("invite_code", sa.String(16), nullable=False),
        sa.Column("parent_account_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("applied_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("approved_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("account_id", name="uq_mall_distribution_member_account"),
        sa.UniqueConstraint("invite_code", name="uq_mall_distribution_member_invite_code"),
    )
    op.create_index("ix_mall_distribution_member_parent_account_id", "mall_distribution_member", ["parent_account_id"])

    op.create_table(
        "mall_distribution_apply",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("note", sa.String(255), nullable=False, server_default=""),
        sa.Column("reviewer_note", sa.String(255), nullable=False, server_default=""),
        sa.Column("reviewed_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("reviewed_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_mall_distribution_apply_account_id", "mall_distribution_apply", ["account_id"])
    op.create_index("ix_mall_distribution_apply_status", "mall_distribution_apply", ["status"])

    op.create_table(
        "mall_distribution_relation",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("ancestor_account_id", sa.String(64), nullable=False),
        sa.Column("depth", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("bound_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        *_timestamps(),
        sa.UniqueConstraint("account_id", "ancestor_account_id", name="uq_mall_distribution_relation"),
    )
    op.create_index("ix_mall_distribution_relation_account_id", "mall_distribution_relation", ["account_id"])
    op.create_index("ix_mall_distribution_relation_ancestor_account_id", "mall_distribution_relation", ["ancestor_account_id"])
    op.create_index(
        "ix_mall_distribution_relation_ancestor_depth",
        "mall_distribution_relation",
        ["ancestor_account_id", "depth"],
    )

    op.create_table(
        "mall_distribution_goods",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("product_id", sa.String(64), nullable=False),
        sa.Column("is_distribution", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("ratio", mysql.DECIMAL(5, 4), nullable=False, server_default="0.0000"),
        sa.Column("level_ratios", sa.JSON(), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("product_id", name="uq_mall_distribution_goods_product"),
    )

    op.create_table(
        "mall_distribution_order_goods",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("order_id", sa.String(64), nullable=False),
        sa.Column("order_item_id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("ratio", mysql.DECIMAL(5, 4), nullable=False, server_default="0.0000"),
        sa.Column("base_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("commission_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("settle_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("invalid_reason", sa.String(255), nullable=False, server_default=""),
        *_timestamps(),
        sa.UniqueConstraint(
            "order_item_id", "account_id", "level", name="uq_mall_distribution_order_goods"
        ),
    )
    op.create_index("ix_mall_distribution_order_goods_order_id", "mall_distribution_order_goods", ["order_id"])
    op.create_index("ix_mall_distribution_order_goods_order_item_id", "mall_distribution_order_goods", ["order_item_id"])
    op.create_index("ix_mall_distribution_order_goods_account_id", "mall_distribution_order_goods", ["account_id"])
    op.create_index("ix_mall_distribution_order_goods_status", "mall_distribution_order_goods", ["status"])

    op.create_table(
        "mall_withdraw_account",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False, server_default="manual"),
        sa.Column("account_info", sa.String(1024), nullable=False, server_default=""),
        sa.Column("account_info_masked", sa.String(255), nullable=False, server_default=""),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
    )
    op.create_index("ix_mall_withdraw_account_account_id", "mall_withdraw_account", ["account_id"])
    op.create_index("ix_mall_withdraw_account_status", "mall_withdraw_account", ["status"])

    op.create_table(
        "mall_withdraw_log",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(32), nullable=False, server_default=""),
        sa.Column("operator_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("note", sa.String(255), nullable=False, server_default=""),
        sa.Column("detail", sa.JSON(), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_mall_withdraw_log_request_id", "mall_withdraw_log", ["request_id"])


def downgrade() -> None:
    op.drop_table("mall_withdraw_log")
    op.drop_table("mall_withdraw_account")
    op.drop_table("mall_distribution_order_goods")
    op.drop_table("mall_distribution_goods")
    op.drop_table("mall_distribution_relation")
    op.drop_table("mall_distribution_apply")
    op.drop_table("mall_distribution_member")
    op.drop_table("mall_distribution_level")
    op.drop_column("mall_withdraw_request", "withdraw_account_id")
    op.drop_column("mall_withdraw_request", "last_error")
    op.drop_column("mall_withdraw_request", "payout_attempts")
    op.drop_column("mall_withdraw_request", "voucher_url")
    op.drop_column("mall_withdraw_request", "payment_no")
