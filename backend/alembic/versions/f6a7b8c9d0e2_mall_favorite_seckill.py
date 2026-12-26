"""mall_favorite_seckill

P1 迭代一（收藏与秒杀）：
1. 新增 mall_favorite 表：一人一品一条，唯一约束 (account_id, product_id)；
2. 新增 mall_seckill_session / mall_seckill_item 表：秒杀场次与独立活动库存；
3. product 表加聚合列 favorite_count（收藏数回写）。

全部 DDL 先经 sa.inspect 判断存在性，幂等可重复执行。

Revision ID: f6a7b8c9d0e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision: str = "f6a7b8c9d0e2"
down_revision: str | Sequence[str] | None = "e6f7a8b9c0d1"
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
    if not _has_table("mall_favorite"):
        op.create_table(
            "mall_favorite",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("account_id", sa.String(64), nullable=False, index=True),
            sa.Column("product_id", sa.String(64), nullable=False, index=True),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.UniqueConstraint("account_id", "product_id", name="uq_mall_favorite_account_product"),
        )
    if not _has_table("mall_seckill_session"):
        op.create_table(
            "mall_seckill_session",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("title", sa.String(128), nullable=False),
            sa.Column("starts_at", mysql.DATETIME(fsp=3), nullable=False),
            sa.Column("ends_at", mysql.DATETIME(fsp=3), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )
    if not _has_table("mall_seckill_item"):
        op.create_table(
            "mall_seckill_item",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("session_id", sa.String(64), nullable=False, index=True),
            sa.Column("sku_id", sa.String(64), nullable=False, index=True),
            sa.Column("seckill_price", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
            sa.Column("activity_stock", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sold", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.UniqueConstraint("session_id", "sku_id", name="uq_mall_seckill_item_session_sku"),
        )
    if not _has_column("product", "favorite_count"):
        op.add_column("product", sa.Column("favorite_count", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    if _has_column("product", "favorite_count"):
        op.drop_column("product", "favorite_count")
    if _has_table("mall_seckill_item"):
        op.drop_table("mall_seckill_item")
    if _has_table("mall_seckill_session"):
        op.drop_table("mall_seckill_session")
    if _has_table("mall_favorite"):
        op.drop_table("mall_favorite")
