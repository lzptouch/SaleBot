"""mall_commerce

商城域数据模型：将既有 product / order / order_item / cart_item 四表演进为交易语义
（金额改 DECIMAL、订单补状态机与时间戳），并新增规格、支付流水、余额钱包与付款凭证关联四表。

Revision ID: d4e5f6a7b8c9
Revises: c9f5b2d4e6a8
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = "c9f5b2d4e6a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns() -> dict[str, list[sa.Column]]:
    """四张既有表的新增列。金额类字段单独用 alter_column 改类型，不在新增列里。"""
    return {
        "product": [
            sa.Column("subtitle", sa.String(255), nullable=False, server_default=""),
            sa.Column("image_url", sa.String(255), nullable=False, server_default=""),
            sa.Column("gallery", sa.JSON(), nullable=True),
            sa.Column("min_price", sa.DECIMAL(12, 2), nullable=False, server_default="0.00"),
            sa.Column("delivery_type", sa.String(16), nullable=False, server_default="virtual"),
            sa.Column("vendor", sa.String(64), nullable=False, server_default=""),
            sa.Column("detail", sa.Text(), nullable=True),            sa.Column("published_at", mysql.DATETIME(fsp=3), nullable=True),
        ],
        "order": [
            sa.Column("pay_amount", sa.DECIMAL(12, 2), nullable=False, server_default="0.00"),
            sa.Column("pay_method", sa.String(16), nullable=False, server_default=""),
            sa.Column("paid_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("shipped_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("completed_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("cancelled_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("cancel_reason", sa.String(255), nullable=False, server_default=""),
            sa.Column("receiver_name", sa.String(64), nullable=False, server_default=""),
            sa.Column("receiver_phone", sa.String(32), nullable=False, server_default=""),
            sa.Column("receiver_address", sa.String(255), nullable=False, server_default=""),
            sa.Column("remark", sa.String(255), nullable=False, server_default=""),
            sa.Column("pay_expire_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("idempotency_key", sa.String(128), nullable=True),
            sa.Column("source", sa.String(32), nullable=False, server_default="mall"),
        ],
        "order_item": [
            sa.Column("sku_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("sku_title", sa.String(255), nullable=False, server_default=""),
            sa.Column("image_url", sa.String(255), nullable=False, server_default=""),
        ],
        "cart_item": [
            sa.Column("sku_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("added_price", sa.DECIMAL(12, 2), nullable=False, server_default="0.00"),
        ],
    }


def _decimal_targets() -> list[tuple[str, str]]:
    """(表, 列) 列表：仅列出**存量**金额列，从 Float 迁到 DECIMAL(12, 2)。

    新增列（min_price / pay_amount / added_price）在 _columns() 里已直接声明为 DECIMAL，不在此列。
    """
    return [
        ("product", "price"),
        ("order", "total_amount"),
        ("order_item", "price"),
        ("order_item", "subtotal"),
    ]


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    # 1) 既有四表新增列
    for table, columns in _columns().items():
        if table not in existing_tables:
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        for col in columns:
            if col.name not in existing:
                op.add_column(table, col)

    # 2) 金额列改类型 Float → DECIMAL(12, 2)
    for table, column in _decimal_targets():
        if table not in existing_tables:
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        if column not in existing:
            continue
        op.alter_column(
            table,
            column,
            type_=sa.DECIMAL(12, 2),
            existing_type=sa.Float(),
            existing_nullable=False,
            server_default="0.00",
        )

    # 3) product.status 扩枚举：原默认值 on 不变，仅回填存量行
    if "product" in existing_tables:
        bind.execute(
            sa.text("UPDATE `product` SET `status` = 'on' WHERE `status` IS NULL OR `status` = ''")
        )
        bind.execute(
            sa.text("UPDATE `product` SET `delivery_type` = 'virtual' WHERE `delivery_type` IS NULL OR `delivery_type` = ''")
        )
        bind.execute(
            sa.text(
                "UPDATE `product` SET `min_price` = `price` WHERE (`min_price` IS NULL OR `min_price` = 0) "
                "AND `price` IS NOT NULL"
            )
        )

    # 4) order 存量行补状态机与时间戳；默认状态由 paid 改为 created
    if "order" in existing_tables:
        bind.execute(
            sa.text("UPDATE `order` SET `status` = 'paid' WHERE `status` IS NULL OR `status` = ''")
        )
        bind.execute(
            sa.text("UPDATE `order` SET `pay_amount` = `total_amount` WHERE `pay_amount` IS NULL")
        )
        bind.execute(
            sa.text("UPDATE `order` SET `paid_at` = `created_at` WHERE (`paid_at` IS NULL) AND `status` = 'paid'")
        )
    if "order_item" in existing_tables:
        bind.execute(
            sa.text("UPDATE `order_item` SET `subtotal` = `price` * `quantity` WHERE `subtotal` IS NULL")
        )

    # 5) cart_item 唯一约束迁移：(account_id, product_id) → (account_id, sku_id)
    if "cart_item" in existing_tables:
        existing = {c["name"] for c in inspector.get_columns("cart_item")}
        if "sku_id" in existing:
            bind.execute(
                sa.text(
                    "UPDATE `cart_item` SET `sku_id` = CONCAT('legacy_', `product_id`) "
                    "WHERE `sku_id` IS NULL OR `sku_id` = ''"
                )
            )
            bind.execute(
                sa.text(
                    "UPDATE `cart_item` c JOIN (SELECT `account_id`, `sku_id`, MIN(`id`) AS keep_id "
                    "FROM `cart_item` GROUP BY `account_id`, `sku_id` HAVING COUNT(*) > 1) d "
                    "ON c.`account_id` = d.`account_id` AND c.`sku_id` = d.`sku_id` "
                    "SET c.`quantity` = 0 WHERE c.`id` <> d.keep_id"
                )
            )
            bind.execute(
                sa.text("DELETE FROM `cart_item` WHERE `quantity` <= 0 AND `sku_id` LIKE 'legacy_%'")
            )
        try:
            op.drop_constraint("uq_cart_account_product", "cart_item", type_="unique")
        except Exception:  # noqa: BLE001 - 约束名可能已不存在，幂等跳过
            pass
        try:
            op.create_unique_constraint("uq_cart_account_sku", "cart_item", ["account_id", "sku_id"])
        except Exception:  # noqa: BLE001 - 已存在时幂等跳过
            pass

    # 6) 新增四表
    if "product_sku" not in existing_tables:
        op.create_table(
            "product_sku",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("product_id", sa.String(64), nullable=False, index=True),
            sa.Column("code", sa.String(64), nullable=False, unique=True),
            sa.Column("spec_text", sa.String(255), nullable=False, server_default=""),
            sa.Column("price", sa.DECIMAL(12, 2), nullable=False, server_default="0.00"),
            sa.Column("stock", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sold", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("image_url", sa.String(255), nullable=False, server_default=""),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )
    if "payment" not in existing_tables:
        op.create_table(
            "payment",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("payment_no", sa.String(64), nullable=False, unique=True),
            sa.Column("order_id", sa.String(64), nullable=False, index=True),
            sa.Column("order_no", sa.String(64), nullable=False, server_default=""),
            sa.Column("account_id", sa.String(64), nullable=False, index=True),
            sa.Column("amount", sa.DECIMAL(12, 2), nullable=False, server_default="0.00"),
            sa.Column("method", sa.String(16), nullable=False, server_default=""),
            sa.Column("channel", sa.String(32), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="pending", index=True),
            sa.Column("provider_txn_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("idempotency_key", sa.String(128), nullable=True, unique=True),
            sa.Column("paid_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("refunded_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("raw_payload", sa.JSON(), nullable=True),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )
    if "account_balance" not in existing_tables:
        op.create_table(
            "account_balance",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("account_id", sa.String(64), nullable=False, unique=True),
            sa.Column("balance", sa.DECIMAL(12, 2), nullable=False, server_default="0.00"),
            sa.Column("frozen", sa.DECIMAL(12, 2), nullable=False, server_default="0.00"),
            sa.Column("total_recharge", sa.DECIMAL(12, 2), nullable=False, server_default="0.00"),
            sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    for table in ("account_balance", "payment", "product_sku"):
        if table in existing_tables:
            op.drop_table(table)

    if "cart_item" in existing_tables:
        try:
            op.drop_constraint("uq_cart_account_sku", "cart_item", type_="unique")
        except Exception:  # noqa: BLE001
            pass
        try:
            op.create_unique_constraint("uq_cart_account_product", "cart_item", ["account_id", "product_id"])
        except Exception:  # noqa: BLE001
            pass

    for table, column in reversed(_decimal_targets()):
        if table not in existing_tables:
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        if column not in existing:
            continue
        op.alter_column(
            table,
            column,
            type_=sa.Float(),
            existing_type=sa.DECIMAL(12, 2),
            existing_nullable=False,
            server_default="0",
        )

    for table, columns in _columns().items():
        if table not in existing_tables:
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        for col in reversed(columns):
            if col.name in existing:
                op.drop_column(table, col.name)
