"""mall_review

P0 商品评价系统：
1. 新增 mall_review 表：按订单明细评价，唯一约束 (order_item_id, account_id) 防重复；
2. product 表加聚合列：avg_rating / review_count（评价创建与审核时回写，读侧不实时聚合）。

全部 DDL 先经 sa.inspect 判断存在性，幂等可重复执行。

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: str | Sequence[str] | None = "d5e6f7a8b9c0"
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
    if not _has_table("mall_review"):
        op.create_table(
            "mall_review",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("order_id", sa.String(64), nullable=False, index=True),
            sa.Column("order_item_id", sa.String(64), nullable=False),
            sa.Column("product_id", sa.String(64), nullable=False, index=True),
            sa.Column("sku_id", sa.String(64), nullable=False, server_default="", index=True),
            sa.Column("account_id", sa.String(64), nullable=False, index=True),
            sa.Column("rating", sa.Integer(), nullable=False, server_default="5"),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("images", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="visible", index=True),
            sa.Column("reply", sa.Text(), nullable=False),
            sa.Column("replied_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("helpful_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.UniqueConstraint("order_item_id", "account_id", name="uq_mall_review_item_account"),
        )
    if not _has_column("product", "avg_rating"):
        op.add_column("product", sa.Column("avg_rating", mysql.DECIMAL(3, 2), nullable=False, server_default="0.00"))
    if not _has_column("product", "review_count"):
        op.add_column("product", sa.Column("review_count", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    if _has_column("product", "review_count"):
        op.drop_column("product", "review_count")
    if _has_column("product", "avg_rating"):
        op.drop_column("product", "avg_rating")
    if _has_table("mall_review"):
        op.drop_table("mall_review")
