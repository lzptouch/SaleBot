"""m11_mobile_push：移动设备、通知偏好与推送投递记录

Revision ID: m11_mobile_push
Revises: m10_account_lifecycle
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "m11_mobile_push"
down_revision = "m10_account_lifecycle"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
    ]


def upgrade() -> None:
    op.create_table(
        "mobile_device",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("install_id", sa.String(128), nullable=False),
        sa.Column("platform", sa.String(16), nullable=False, server_default=""),
        sa.Column("app_version", sa.String(32), nullable=False, server_default=""),
        sa.Column("push_provider", sa.String(16), nullable=False, server_default=""),
        sa.Column("push_token", sa.String(1024), nullable=False, server_default=""),
        sa.Column("push_permission", sa.String(16), nullable=False, server_default="undetermined"),
        sa.Column("push_enabled", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("push_error", sa.String(255), nullable=False, server_default=""),
        sa.Column("last_seen_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("install_id", name="uq_mobile_device_install_id"),
    )
    op.create_index("ix_mobile_device_account_id", "mobile_device", ["account_id"])

    op.create_table(
        "mobile_notification_preference",
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("message_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("order_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("after_sale_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("system_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("marketing_enabled", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("marketing_consent_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("account_id"),
    )

    op.create_table(
        "mobile_push_delivery",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("device_id", sa.String(64), nullable=False),
        sa.Column("dedup_key", sa.String(191), nullable=False),
        sa.Column("category", sa.String(16), nullable=False, server_default=""),
        sa.Column("title", sa.String(128), nullable=False, server_default=""),
        sa.Column("body", sa.String(255), nullable=False, server_default=""),
        sa.Column("deep_link", sa.String(512), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("provider", sa.String(16), nullable=False, server_default=""),
        sa.Column("provider_message_id", sa.String(128), nullable=False, server_default=""),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(255), nullable=False, server_default=""),
        sa.Column("sent_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_id", "dedup_key", name="uq_mobile_push_delivery_device_key"),
    )
    op.create_index("ix_mobile_push_delivery_account_id", "mobile_push_delivery", ["account_id"])
    op.create_index("ix_mobile_push_delivery_device_id", "mobile_push_delivery", ["device_id"])
    op.create_index("ix_mobile_push_delivery_status", "mobile_push_delivery", ["status"])


def downgrade() -> None:
    op.drop_index("ix_mobile_push_delivery_status", table_name="mobile_push_delivery")
    op.drop_index("ix_mobile_push_delivery_device_id", table_name="mobile_push_delivery")
    op.drop_index("ix_mobile_push_delivery_account_id", table_name="mobile_push_delivery")
    op.drop_table("mobile_push_delivery")
    op.drop_table("mobile_notification_preference")
    op.drop_index("ix_mobile_device_account_id", table_name="mobile_device")
    op.drop_table("mobile_device")
