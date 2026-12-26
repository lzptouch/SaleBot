"""mall_points_refund_quality

P1~P3 剩余功能统一迁移：
1. 新增 mall_point_account / mall_point_flow：积分钱包与流水（流水 ref_id 唯一幂等）；
2. 新增 mall_refund_request：售后单（部分退款 / 退货退款，独立子状态机）；
3. 既有表加列：order.points_used / order.refunded_amount；service_sessions.summary（AI 质检摘要）。

全部 DDL 先经 sa.inspect 判断存在性，幂等可重复执行。

Revision ID: a1b2c3d4e5f7
Revises: f6a7b8c9d0e2
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision: str = "a1b2c3d4e5f7"
down_revision: str | Sequence[str] | None = "f6a7b8c9d0e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_table(name: str) -> bool:
    conn = op.get_bind()
    return sa.inspect(conn).has_table(name)


def _has_column(table: str, column: str) -> bool:
    conn = op.get_bind()
    cols = sa.inspect(conn).get_columns(table)
    return any(c["name"] == column for c in cols)


def upgrade() -> None:
    if not _has_table("mall_point_account"):
        op.create_table(
            "mall_point_account",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("account_id", sa.String(64), nullable=False, unique=True),
            sa.Column("balance", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_earned", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )
    if not _has_table("mall_point_flow"):
        op.create_table(
            "mall_point_flow",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("account_id", sa.String(64), nullable=False, index=True),
            sa.Column("change", sa.Integer(), nullable=False),
            sa.Column("balance_after", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("reason", sa.String(64), nullable=False, server_default=""),
            sa.Column("ref_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.UniqueConstraint("account_id", "ref_id", name="uq_mall_point_flow_account_ref"),
        )
    if not _has_table("mall_refund_request"):
        op.create_table(
            "mall_refund_request",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("refund_no", sa.String(64), nullable=False, unique=True),
            sa.Column("order_id", sa.String(64), nullable=False, index=True),
            sa.Column("order_item_id", sa.String(64), nullable=False, default=""),
            sa.Column("account_id", sa.String(64), nullable=False, index=True),
            sa.Column("type", sa.String(16), nullable=False, server_default="refund_only"),
            sa.Column("amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
            sa.Column("reason", sa.String(255), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="applied", index=True),
            sa.Column("logistics_no", sa.String(64), nullable=False, default=""),
            sa.Column("operator_note", sa.String(255), nullable=False, default=""),
            sa.Column("applied_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("approved_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("refunded_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )
    if not _has_column("order", "points_used"):
        op.add_column("order", sa.Column("points_used", sa.Integer(), nullable=False, server_default="0"))
    if not _has_column("order", "refunded_amount"):
        op.add_column("order", sa.Column("refunded_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"))
    if not _has_column("service_sessions", "summary"):
        op.add_column("service_sessions", sa.Column("summary", sa.JSON(), nullable=True))


def downgrade() -> None:
    if _has_column("service_sessions", "summary"):
        op.drop_column("service_sessions", "summary")
    if _has_column("order", "refunded_amount"):
        op.drop_column("order", "refunded_amount")
    if _has_column("order", "points_used"):
        op.drop_column("order", "points_used")
    if _has_table("mall_refund_request"):
        op.drop_table("mall_refund_request")
    if _has_table("mall_point_flow"):
        op.drop_table("mall_point_flow")
    if _has_table("mall_point_account"):
        op.drop_table("mall_point_account")
