"""mall_marketing_and_inbox

商城丰富化与三类消息中心（P0）：
1. 新增 6 张商城运营表：mall_category / mall_banner / mall_recommend /
   mall_coupon / mall_user_coupon / mall_address。
2. 既有表加列：product.category_id；order.user_coupon_id / discount_amount /
   activity_id / address_id；user_message.category / dedup_key；
   service_sessions.user_last_read_seq。
3. 历史热销推送（kind='hot_product'）回填 category='promotion'。

全部 DDL 先经 sa.inspect 判断存在性，幂等可重复执行。

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision: str = "c4d5e6f7a8b9"
down_revision: str | Sequence[str] | None = "b3c4d5e6f7a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


NEW_TABLES: dict[str, list[sa.Column]] = {
    "mall_category": [
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("parent_id", sa.String(64), nullable=False, server_default="", index=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("icon", sa.String(255), nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
    ],
    "mall_banner": [
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(128), nullable=False, server_default=""),
        sa.Column("image_url", sa.String(512), nullable=False, server_default=""),
        sa.Column("link_type", sa.String(16), nullable=False, server_default="product"),
        sa.Column("link_value", sa.String(255), nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("starts_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("ends_at", mysql.DATETIME(fsp=3), nullable=True),
    ],
    "mall_recommend": [
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("pool", sa.String(32), nullable=False, index=True),
        sa.Column("product_id", sa.String(64), nullable=False, index=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.UniqueConstraint("pool", "product_id", name="uq_mall_recommend_pool_product"),
    ],
    "mall_coupon": [
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(128), nullable=False),
        sa.Column("type", sa.String(16), nullable=False, server_default="cash"),
        sa.Column("threshold_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("discount_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        sa.Column("discount_rate", mysql.DECIMAL(4, 3), nullable=False, server_default="1.000"),
        sa.Column("total_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("claimed_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("per_user_limit", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("valid_type", sa.String(16), nullable=False, server_default="fixed"),
        sa.Column("starts_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("ends_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("valid_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("scope_type", sa.String(16), nullable=False, server_default="all"),
        sa.Column("scope_ids", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
    ],
    "mall_user_coupon": [
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("coupon_id", sa.String(64), nullable=False, index=True),
        sa.Column("account_id", sa.String(64), nullable=False, index=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="unused", index=True),
        sa.Column("order_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("claimed_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("expire_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("used_at", mysql.DATETIME(fsp=3), nullable=True),
    ],
    "mall_address": [
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False, index=True),
        sa.Column("receiver_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("receiver_phone", sa.String(32), nullable=False, server_default=""),
        sa.Column("region", sa.String(128), nullable=False, server_default=""),
        sa.Column("detail", sa.String(255), nullable=False, server_default=""),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("0")),
    ],
}

COLUMN_SPECS: dict[str, dict[str, sa.Column]] = {
    "product": {
        "category_id": sa.Column("category_id", sa.String(64), nullable=False, server_default="", index=True),
    },
    "order": {
        "user_coupon_id": sa.Column("user_coupon_id", sa.String(64), nullable=False, server_default=""),
        "discount_amount": sa.Column("discount_amount", mysql.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        "activity_id": sa.Column("activity_id", sa.String(64), nullable=False, server_default=""),
        "address_id": sa.Column("address_id", sa.String(64), nullable=False, server_default=""),
    },
    "user_message": {
        "category": sa.Column("category", sa.String(16), nullable=False, server_default="system", index=True),
        "dedup_key": sa.Column("dedup_key", sa.String(128), nullable=False, server_default=""),
    },
    "service_sessions": {
        "user_last_read_seq": sa.Column("user_last_read_seq", sa.BigInteger(), nullable=False, server_default="0"),
    },
}


def _with_timestamps(columns: list[sa.Column]) -> list[sa.Column]:
    return [
        *columns,
        sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
    ]


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    for table_name, columns in NEW_TABLES.items():
        if table_name not in existing_tables:
            op.create_table(table_name, *_with_timestamps(columns))

    for table_name, specs in COLUMN_SPECS.items():
        if table_name not in existing_tables:
            continue
        existing_cols = {col["name"] for col in sa.inspect(bind).get_columns(table_name)}
        for col_name, col in specs.items():
            if col_name not in existing_cols:
                op.add_column(table_name, col)

    if "user_message" in existing_tables:
        op.execute("UPDATE user_message SET category = 'promotion' WHERE kind = 'hot_product'")
        indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("user_message")}
        if "ix_user_message_account_category_read" not in indexes:
            op.create_index(
                "ix_user_message_account_category_read",
                "user_message",
                ["account_id", "category", "read_at"],
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "user_message" in existing_tables:
        indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("user_message")}
        if "ix_user_message_account_category_read" in indexes:
            op.drop_index("ix_user_message_account_category_read", table_name="user_message")

    for table_name, specs in COLUMN_SPECS.items():
        if table_name not in existing_tables:
            continue
        existing_cols = {col["name"] for col in sa.inspect(bind).get_columns(table_name)}
        for col_name in reversed(list(specs)):
            if col_name in existing_cols:
                op.drop_column(table_name, col_name)

    for table_name in reversed(list(NEW_TABLES)):
        if table_name in existing_tables:
            op.drop_table(table_name)
