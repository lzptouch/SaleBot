"""m8_mall_platform：阶段 6 短信、消息模板、任务配置与第三方账号绑定。

Revision ID: m8_mall_platform
Revises: m7_mall_fulfillment
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "m8_mall_platform"
down_revision = "m7_mall_fulfillment"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
    ]


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _has_column(table: str, column: str) -> bool:
    try:
        return any(col["name"] == column for col in sa.inspect(op.get_bind()).get_columns(table))
    except Exception:  # noqa: BLE001
        return False


def upgrade() -> None:
    if not _has_column("mall_file", "provider"):
        op.add_column("mall_file", sa.Column("provider", sa.String(32), nullable=False, server_default="local"))

    if not _has_table("mall_sms_log"):
        op.create_table(
            "mall_sms_log",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("mobile", sa.String(32), nullable=False),
            sa.Column("purpose", sa.String(32), nullable=False, server_default=""),
            sa.Column("template_code", sa.String(64), nullable=False, server_default=""),
            sa.Column("provider", sa.String(32), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="sent"),
            sa.Column("provider_msg_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("error", sa.String(255), nullable=False, server_default=""),
            sa.Column("code_hash", sa.String(64), nullable=False, server_default=""),
            sa.Column("ip", sa.String(64), nullable=False, server_default=""),
            sa.Column("scene", sa.String(16), nullable=False, server_default="code"),
            *_timestamps(),
        )
        op.create_index("ix_mall_sms_log_mobile", "mall_sms_log", ["mobile"])
        op.create_index("ix_mall_sms_log_status", "mall_sms_log", ["status"])

    if not _has_table("mall_message_template"):
        op.create_table(
            "mall_message_template",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("scene", sa.String(64), nullable=False),
            sa.Column("name", sa.String(64), nullable=False, server_default=""),
            sa.Column("channels", sa.JSON(), nullable=True),
            sa.Column("title", sa.String(128), nullable=False, server_default=""),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            *_timestamps(),
            sa.UniqueConstraint("scene", name="uq_mall_message_template_scene"),
        )
        op.create_index("ix_mall_message_template_status", "mall_message_template", ["status"])

    if not _has_table("mall_notify_log"):
        op.create_table(
            "mall_notify_log",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("scene", sa.String(64), nullable=False, server_default=""),
            sa.Column("channel", sa.String(16), nullable=False, server_default="site"),
            sa.Column("account_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("target", sa.String(128), nullable=False, server_default=""),
            sa.Column("title", sa.String(128), nullable=False, server_default=""),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="sent"),
            sa.Column("provider_msg_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("error", sa.String(255), nullable=False, server_default=""),
            sa.Column("idempotency_key", sa.String(128), nullable=True, unique=True),
            sa.Column("payload", sa.JSON(), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_mall_notify_log_scene", "mall_notify_log", ["scene"])
        op.create_index("ix_mall_notify_log_account_id", "mall_notify_log", ["account_id"])
        op.create_index("ix_mall_notify_log_status", "mall_notify_log", ["status"])

    if not _has_table("mall_cron_job"):
        op.create_table(
            "mall_cron_job",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False, server_default=""),
            sa.Column("key", sa.String(64), nullable=False),
            sa.Column("cron", sa.String(64), nullable=False, server_default="* * * * *"),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default="1"),
            sa.Column("last_run_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("last_result", sa.Text(), nullable=False),
            sa.Column("last_error", sa.String(255), nullable=False, server_default=""),
            sa.Column("run_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("fail_count", sa.Integer(), nullable=False, server_default="0"),
            *_timestamps(),
            sa.UniqueConstraint("key", name="uq_mall_cron_job_key"),
        )

    if not _has_table("mall_user_auth"):
        op.create_table(
            "mall_user_auth",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("account_id", sa.String(64), nullable=False),
            sa.Column("provider", sa.String(32), nullable=False, server_default="wechat_mini"),
            sa.Column("openid", sa.String(128), nullable=False, server_default=""),
            sa.Column("unionid", sa.String(128), nullable=False, server_default=""),
            sa.Column("nickname", sa.String(128), nullable=False, server_default=""),
            sa.Column("avatar", sa.String(512), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            *_timestamps(),
            sa.UniqueConstraint("provider", "openid", name="uq_mall_user_auth_provider_openid"),
            sa.UniqueConstraint("account_id", "provider", name="uq_mall_user_auth_account_provider"),
        )
        op.create_index("ix_mall_user_auth_account_id", "mall_user_auth", ["account_id"])
        op.create_index("ix_mall_user_auth_openid", "mall_user_auth", ["openid"])


def downgrade() -> None:
    for table in ("mall_user_auth", "mall_cron_job", "mall_notify_log", "mall_message_template", "mall_sms_log"):
        if _has_table(table):
            op.drop_table(table)
    if _has_column("mall_file", "provider"):
        op.drop_column("mall_file", "provider")
