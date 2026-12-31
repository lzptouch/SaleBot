"""m5_mall_marketing：阶段 3 营销玩法（券/秒杀扩展、拼团、砍价、签到、抽奖）。

Revision ID: m5_mall_marketing
Revises: m4_mall_ads
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "m5_mall_marketing"
down_revision = "m4_mall_ads"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
    ]


def upgrade() -> None:
    # ---- 既有表扩展（可空/带默认值，兼容旧数据） ----
    op.add_column("mall_coupon", sa.Column("get_type", sa.String(16), nullable=False, server_default="claim"))
    op.add_column("mall_user_coupon", sa.Column("source", sa.String(16), nullable=False, server_default="claim"))
    op.add_column("mall_user_coupon", sa.Column("granted_by", sa.String(64), nullable=False, server_default=""))
    op.add_column("mall_seckill_item", sa.Column("per_user_limit", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("mall_seckill_item", sa.Column("status", sa.String(16), nullable=False, server_default="on"))
    op.create_index("ix_mall_seckill_item_status", "mall_seckill_item", ["status"])
    op.add_column("mall_member_profile", sa.Column("invited_by", sa.String(64), nullable=False, server_default=""))
    op.create_index("ix_mall_member_profile_invited_by", "mall_member_profile", ["invited_by"])
    op.add_column("mall_activity_area", sa.Column("config", sa.JSON(), nullable=True))

    # ---- 拼团 ----
    op.create_table(
        "mall_team_activity",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("product_id", sa.String(64), nullable=False),
        sa.Column("sku_id", sa.String(64), nullable=False),
        sa.Column("team_price", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("people_num", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("time_limit_seconds", sa.Integer(), nullable=False, server_default="86400"),
        sa.Column("starts_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("ends_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("stock", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sold", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("per_user_limit", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index("ix_mall_team_activity_product_id", "mall_team_activity", ["product_id"])
    op.create_index("ix_mall_team_activity_sku_id", "mall_team_activity", ["sku_id"])
    op.create_index("ix_mall_team_activity_status", "mall_team_activity", ["status"])

    op.create_table(
        "mall_team_found",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("activity_id", sa.String(64), nullable=False),
        sa.Column("leader_account_id", sa.String(64), nullable=False),
        sa.Column("need", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("joined", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("expire_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("order_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("success_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("failed_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_mall_team_found_activity_id", "mall_team_found", ["activity_id"])
    op.create_index("ix_mall_team_found_leader_account_id", "mall_team_found", ["leader_account_id"])
    op.create_index("ix_mall_team_found_status", "mall_team_found", ["status"])
    op.create_index("ix_mall_team_found_expire_at", "mall_team_found", ["expire_at"])

    op.create_table(
        "mall_team_follow",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("found_id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("order_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("is_leader", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("joined_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("found_id", "account_id", name="uq_mall_team_follow_found_account"),
    )
    op.create_index("ix_mall_team_follow_found_id", "mall_team_follow", ["found_id"])
    op.create_index("ix_mall_team_follow_account_id", "mall_team_follow", ["account_id"])
    op.create_index("ix_mall_team_follow_order_id", "mall_team_follow", ["order_id"])
    op.create_index("ix_mall_team_follow_status", "mall_team_follow", ["status"])

    # ---- 砍价 ----
    op.create_table(
        "mall_bargain",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("product_id", sa.String(64), nullable=False),
        sa.Column("sku_id", sa.String(64), nullable=False),
        sa.Column("start_price", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("floor_price", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("starts_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("ends_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("time_limit_seconds", sa.Integer(), nullable=False, server_default="86400"),
        sa.Column("limit_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("knife_min_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="1.00"),
        sa.Column("knife_max_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="5.00"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index("ix_mall_bargain_product_id", "mall_bargain", ["product_id"])
    op.create_index("ix_mall_bargain_sku_id", "mall_bargain", ["sku_id"])
    op.create_index("ix_mall_bargain_status", "mall_bargain", ["status"])

    op.create_table(
        "mall_bargain_launch",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("bargain_id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("current_price", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("status", sa.String(16), nullable=False, server_default="ongoing"),
        sa.Column("expire_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("order_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("success_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint("idempotency_key", name="uq_mall_bargain_launch_idempotency"),
    )
    op.create_index("ix_mall_bargain_launch_bargain_id", "mall_bargain_launch", ["bargain_id"])
    op.create_index("ix_mall_bargain_launch_account_id", "mall_bargain_launch", ["account_id"])
    op.create_index("ix_mall_bargain_launch_status", "mall_bargain_launch", ["status"])
    op.create_index("ix_mall_bargain_launch_expire_at", "mall_bargain_launch", ["expire_at"])

    op.create_table(
        "mall_bargain_knife",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("launch_id", sa.String(64), nullable=False),
        sa.Column("helper_account_id", sa.String(64), nullable=False),
        sa.Column("amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        *_timestamps(),
        sa.UniqueConstraint("launch_id", "helper_account_id", name="uq_mall_bargain_knife_launch_helper"),
    )
    op.create_index("ix_mall_bargain_knife_launch_id", "mall_bargain_knife", ["launch_id"])
    op.create_index("ix_mall_bargain_knife_helper_account_id", "mall_bargain_knife", ["helper_account_id"])

    # ---- 签到 ----
    op.create_table(
        "mall_sign_rule",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("reward_integral", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reward_growth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_cycle", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
        sa.UniqueConstraint("days", name="uq_mall_sign_rule_days"),
    )
    op.create_index("ix_mall_sign_rule_status", "mall_sign_rule", ["status"])

    op.create_table(
        "mall_sign_record",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("sign_date", sa.String(10), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("reward_integral", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reward_growth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rule_id", sa.String(64), nullable=False, server_default=""),
        *_timestamps(),
        sa.UniqueConstraint("account_id", "sign_date", name="uq_mall_sign_record_account_date"),
    )
    op.create_index("ix_mall_sign_record_account_id", "mall_sign_record", ["account_id"])

    # ---- 积分抽奖 ----
    op.create_table(
        "mall_luckdraw_prize",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("prize_type", sa.String(16), nullable=False, server_default="none"),
        sa.Column("value", sa.String(128), nullable=False, server_default=""),
        sa.Column("weight", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("stock", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index("ix_mall_luckdraw_prize_status", "mall_luckdraw_prize", ["status"])

    op.create_table(
        "mall_luckdraw_record",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("prize_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("prize_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("prize_type", sa.String(16), nullable=False, server_default="none"),
        sa.Column("cost_integral", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("result", sa.String(32), nullable=False, server_default="none"),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("request_id", sa.String(128), nullable=False, server_default=""),
        *_timestamps(),
        sa.UniqueConstraint("idempotency_key", name="uq_mall_luckdraw_record_idempotency"),
    )
    op.create_index("ix_mall_luckdraw_record_account_id", "mall_luckdraw_record", ["account_id"])
    op.create_index("ix_mall_luckdraw_record_prize_id", "mall_luckdraw_record", ["prize_id"])


def downgrade() -> None:
    op.drop_table("mall_luckdraw_record")
    op.drop_table("mall_luckdraw_prize")
    op.drop_table("mall_sign_record")
    op.drop_table("mall_sign_rule")
    op.drop_table("mall_bargain_knife")
    op.drop_table("mall_bargain_launch")
    op.drop_table("mall_bargain")
    op.drop_table("mall_team_follow")
    op.drop_table("mall_team_found")
    op.drop_table("mall_team_activity")

    op.drop_column("mall_activity_area", "config")
    op.drop_index("ix_mall_member_profile_invited_by", table_name="mall_member_profile")
    op.drop_column("mall_member_profile", "invited_by")
    op.drop_index("ix_mall_seckill_item_status", table_name="mall_seckill_item")
    op.drop_column("mall_seckill_item", "status")
    op.drop_column("mall_seckill_item", "per_user_limit")
    op.drop_column("mall_user_coupon", "granted_by")
    op.drop_column("mall_user_coupon", "source")
    op.drop_column("mall_coupon", "get_type")
