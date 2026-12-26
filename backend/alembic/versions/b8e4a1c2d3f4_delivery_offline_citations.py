"""delivery_offline_citations

为 `sales_candidates` 增加引用与投递对账列，为 `offline_message` 增加完整消息 payload。
检查列存在性，兼容启动时 create_all 已建列的场景。

Revision ID: b8e4a1c2d3f4
Revises: a7c91e2d4f60
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision: str = "b8e4a1c2d3f4"
down_revision: str | Sequence[str] | None = "a7c91e2d4f60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _candidate_columns() -> list[sa.Column]:
    return [
        sa.Column("citations", sa.JSON(), nullable=True),
        sa.Column("delivery_attempts", sa.Integer(), nullable=True),
        sa.Column("delivery_error", sa.String(500), nullable=True),
        sa.Column("next_retry_at", mysql.DATETIME(fsp=3), nullable=True),
    ]


def _offline_columns() -> list[sa.Column]:
    return [sa.Column("payload", sa.JSON(), nullable=True)]


def upgrade() -> None:
    bind = op.get_bind()
    candidate_existing = {col["name"] for col in sa.inspect(bind).get_columns("sales_candidates")}
    for column in _candidate_columns():
        if column.name not in candidate_existing:
            op.add_column("sales_candidates", column)
    offline_existing = {col["name"] for col in sa.inspect(bind).get_columns("offline_message")}
    for column in _offline_columns():
        if column.name not in offline_existing:
            op.add_column("offline_message", column)


def downgrade() -> None:
    bind = op.get_bind()
    candidate_existing = {col["name"] for col in sa.inspect(bind).get_columns("sales_candidates")}
    for column in reversed(_candidate_columns()):
        if column.name in candidate_existing:
            op.drop_column("sales_candidates", column.name)
    offline_existing = {col["name"] for col in sa.inspect(bind).get_columns("offline_message")}
    for column in reversed(_offline_columns()):
        if column.name in offline_existing:
            op.drop_column("offline_message", column.name)
