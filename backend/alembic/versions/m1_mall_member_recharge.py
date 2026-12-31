"""m1_mall_member_recharge：会员资产、充值、提现与订单折扣快照。

Revision ID: m1_mall_member_recharge
Revises: w3_reconcile_diff
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "m1_mall_member_recharge"
down_revision = "w3_reconcile_diff"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=3),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(3)"),
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=3),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(3)"),
        ),
    ]


def upgrade() -> None:
    op.add_column(
        "order",
        sa.Column("member_discount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "order",
        sa.Column("coupon_discount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "order",
        sa.Column("points_discount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
    )

    op.create_table(
        "mall_member_level",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("growth_threshold", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("discount_rate", mysql.DECIMAL(4, 3), nullable=False, server_default="1.000"),
        sa.Column("icon", sa.String(255), nullable=False, server_default=""),
        sa.Column("benefits", sa.JSON(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
        sa.UniqueConstraint("name", name="uq_mall_member_level_name"),
    )
    op.create_index("ix_mall_member_level_growth_threshold", "mall_member_level", ["growth_threshold"])
    op.create_index("ix_mall_member_level_status", "mall_member_level", ["status"])

    op.create_table(
        "mall_member_profile",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("level_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("group_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("growth_value", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_consume", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("pay_password_hash", sa.String(255), nullable=False, server_default=""),
        sa.Column("pay_password_failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pay_password_locked_until", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("pay_password_set_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("account_id", name="uq_mall_member_profile_account"),
    )
    op.create_index("ix_mall_member_profile_level_id", "mall_member_profile", ["level_id"])

    op.create_table(
        "mall_account_log",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("asset_type", sa.String(16), nullable=False, server_default="balance"),
        sa.Column("change", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("balance_after", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("frozen_after", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("reason", sa.String(64), nullable=False, server_default=""),
        sa.Column("ref_id", sa.String(128), nullable=False, server_default=""),
        *_timestamps(),
        sa.UniqueConstraint(
            "account_id", "asset_type", "ref_id", name="uq_mall_account_log_ref"
        ),
    )
    op.create_index("ix_mall_account_log_account_id", "mall_account_log", ["account_id"])
    op.create_index("ix_mall_account_log_asset_type", "mall_account_log", ["asset_type"])
    op.create_index(
        "ix_mall_account_log_account_asset_created",
        "mall_account_log",
        ["account_id", "asset_type", "created_at"],
    )

    op.create_table(
        "mall_recharge_template",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(128), nullable=False),
        sa.Column("amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("bonus_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("points_bonus", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("growth_bonus", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
    )
    op.create_index("ix_mall_recharge_template_status", "mall_recharge_template", ["status"])

    op.create_table(
        "mall_recharge_order",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("recharge_no", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("template_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("bonus_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("points_bonus", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("growth_bonus", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pay_method", sa.String(16), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("payment_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("paid_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("cancelled_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("recharge_no", name="uq_mall_recharge_order_no"),
        sa.UniqueConstraint("idempotency_key", name="uq_mall_recharge_order_idempotency"),
    )
    op.create_index("ix_mall_recharge_order_account_id", "mall_recharge_order", ["account_id"])
    op.create_index("ix_mall_recharge_order_status", "mall_recharge_order", ["status"])

    op.create_table(
        "mall_withdraw_request",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("withdraw_no", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("fee_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("actual_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("channel", sa.String(16), nullable=False, server_default="manual"),
        sa.Column("account_info", sa.String(255), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("reviewer_note", sa.String(255), nullable=False, server_default=""),
        sa.Column("reviewed_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("reviewed_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("paid_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("withdraw_no", name="uq_mall_withdraw_request_no"),
        sa.UniqueConstraint("idempotency_key", name="uq_mall_withdraw_request_idempotency"),
    )
    op.create_index("ix_mall_withdraw_request_account_id", "mall_withdraw_request", ["account_id"])
    op.create_index("ix_mall_withdraw_request_channel", "mall_withdraw_request", ["channel"])
    op.create_index("ix_mall_withdraw_request_status", "mall_withdraw_request", ["status"])


def downgrade() -> None:
    op.drop_table("mall_withdraw_request")
    op.drop_table("mall_recharge_order")
    op.drop_table("mall_recharge_template")
    op.drop_table("mall_account_log")
    op.drop_table("mall_member_profile")
    op.drop_table("mall_member_level")
    op.drop_column("order", "points_discount")
    op.drop_column("order", "coupon_discount")
    op.drop_column("order", "member_discount")
