"""w7_outbox：事务性 outbox 事件表（W7-6 原语）

Revision ID: w7_outbox
Revises: a1b2c3d4e5f7
Create Date: 2026-12-26

供业务侧「业务写入 + 事件发布」同事务（INSERT IGNORE 幂等），
消费 job 异步投递；死信可人工重放。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "w7_outbox"
down_revision = "a1b2c3d4e5f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "outbox_event",
        sa.Column("id", mysql.BIGINT(), primary_key=True, autoincrement=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("dedup_key", sa.String(128), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempts", mysql.BIGINT(), nullable=False, server_default="0"),
        sa.Column("next_retry_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("last_error", sa.String(500), nullable=False, server_default=""),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.UniqueConstraint("dedup_key", name="uq_outbox_dedup_key"),
    )
    op.create_index("ix_outbox_event_event_type", "outbox_event", ["event_type"])
    op.create_index("ix_outbox_event_status", "outbox_event", ["status"])
    op.create_index("ix_outbox_event_next_retry_at", "outbox_event", ["next_retry_at"])


def downgrade() -> None:
    op.drop_table("outbox_event")
