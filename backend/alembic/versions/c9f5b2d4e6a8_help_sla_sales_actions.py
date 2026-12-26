"""help_sla_sales_actions

新增帮助中心、销售报价/跟进/预约表，并为会话与转人工/工单补充渠道与 SLA 字段。

Revision ID: c9f5b2d4e6a8
Revises: b8e4a1c2d3f4
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision: str = "c9f5b2d4e6a8"
down_revision: str | Sequence[str] | None = "b8e4a1c2d3f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table, columns in {
        "handoff_tasks": [
            sa.Column("first_response_due_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("first_response_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("sla_breached_at", mysql.DATETIME(fsp=3), nullable=True),
        ],
        "ticket": [
            sa.Column("first_response_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("sla_breached_at", mysql.DATETIME(fsp=3), nullable=True),
        ],
        "service_sessions": [
            sa.Column("channel", sa.String(16), nullable=True),
        ],
    }.items():
        existing = {c["name"] for c in inspector.get_columns(table)}
        for col in columns:
            if col.name not in existing:
                op.add_column(table, col)

    existing_tables = set(inspector.get_table_names())
    if "help_articles" not in existing_tables:
        op.create_table(
            "help_articles",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("slug", sa.String(160), nullable=False, unique=True),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("category", sa.String(64), nullable=False),
            sa.Column("summary", sa.String(500), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("keywords", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("view_count", sa.Integer(), nullable=False),
            sa.Column("helpful_count", sa.Integer(), nullable=False),
            sa.Column("created_by", sa.String(64), nullable=False),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )
    if "sales_quotes" not in existing_tables:
        op.create_table(
            "sales_quotes",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("quote_no", sa.String(64), nullable=False, unique=True),
            sa.Column("account_id", sa.String(64), nullable=False, index=True),
            sa.Column("thread_id", sa.String(128), nullable=False, index=True),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("items", sa.JSON(), nullable=False),
            sa.Column("total_amount", sa.Float(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, index=True),
            sa.Column("note", sa.String(500), nullable=False),
            sa.Column("created_by", sa.String(64), nullable=False),
            sa.Column("accepted_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )
    if "sales_followups" not in existing_tables:
        op.create_table(
            "sales_followups",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("account_id", sa.String(64), nullable=False, index=True),
            sa.Column("thread_id", sa.String(128), nullable=False, index=True),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("due_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, index=True),
            sa.Column("owner_id", sa.String(64), nullable=False),
            sa.Column("note", sa.String(500), nullable=False),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )
    if "sales_appointments" not in existing_tables:
        op.create_table(
            "sales_appointments",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("account_id", sa.String(64), nullable=False, index=True),
            sa.Column("thread_id", sa.String(128), nullable=False, index=True),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("start_at", mysql.DATETIME(fsp=3), nullable=False),
            sa.Column("duration_minutes", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, index=True),
            sa.Column("created_by", sa.String(64), nullable=False),
            sa.Column("note", sa.String(500), nullable=False),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )


def downgrade() -> None:
    for table in ("sales_appointments", "sales_followups", "sales_quotes", "help_articles"):
        op.drop_table(table)
