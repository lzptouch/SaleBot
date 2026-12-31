"""m7_mall_fulfillment：阶段 5 履约、自提核销、售后增强、面单与打印。

Revision ID: m7_mall_fulfillment
Revises: m6_mall_distribution
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "m7_mall_fulfillment"
down_revision = "m6_mall_distribution"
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


def _add_column(table: str, column: sa.Column) -> None:
    if not _has_column(table, column.name):
        op.add_column(table, column)


def _money(name: str, default: str = "0.00") -> sa.Column:
    return sa.Column(name, mysql.DECIMAL(12, 2), nullable=False, server_default=default)


def upgrade() -> None:
    # ---- order / product 扩展（默认值兼容历史数据） ----
    _add_column("product", sa.Column("freight_template_id", sa.String(64), nullable=False, server_default=""))
    if not any(i["name"] == "ix_product_freight_template_id" for i in sa.inspect(op.get_bind()).get_indexes("product")):
        op.create_index("ix_product_freight_template_id", "product", ["freight_template_id"])

    for name, default in (
        ("order_type", "normal"), ("order_source", "h5"), ("shipping_status", "none"),
        ("refund_status", "none"), ("delivery_type", "express"), ("selffetch_shop_id", ""),
        ("verification_code", ""), ("verification_status", "none"), ("admin_remark", ""),
    ):
        length = 255 if name == "admin_remark" else (64 if name in {"selffetch_shop_id", "verification_code"} else 16)
        _add_column("order", sa.Column(name, sa.String(length), nullable=False, server_default=default))
    _add_column("order", _money("shipping_fee"))
    _add_column("order", sa.Column("deleted_at", mysql.DATETIME(fsp=3), nullable=True))
    if not any(i["name"] == "ix_order_order_type" for i in sa.inspect(op.get_bind()).get_indexes("order")):
        op.create_index("ix_order_order_type", "order", ["order_type"])

    # ---- mall_refund_request 扩展 ----
    _add_column("mall_refund_request", sa.Column("return_company_code", sa.String(32), nullable=False, server_default=""))
    _add_column("mall_refund_request", sa.Column("return_tracking_no", sa.String(64), nullable=False, server_default=""))
    _add_column("mall_refund_request", sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"))
    _add_column("mall_refund_request", sa.Column("evidence_images", sa.JSON(), nullable=True))
    _add_column("mall_refund_request", sa.Column("reapplied_from", sa.String(64), nullable=False, server_default=""))

    if not _has_table("mall_freight_template"):
        op.create_table(
            "mall_freight_template",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("type", sa.String(16), nullable=False, server_default="fixed"),
            _money("default_fee"),
            _money("free_threshold"),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            *_timestamps(),
        )
        op.create_index("ix_mall_freight_template_status", "mall_freight_template", ["status"])

    if not _has_table("mall_freight_rule"):
        op.create_table(
            "mall_freight_rule",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("template_id", sa.String(64), nullable=False),
            sa.Column("region_code", sa.String(64), nullable=False),
            _money("fee"),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            *_timestamps(),
            sa.UniqueConstraint("template_id", "region_code", name="uq_mall_freight_rule_region"),
        )
        op.create_index("ix_mall_freight_rule_template_id", "mall_freight_rule", ["template_id"])

    if not _has_table("mall_express_company"):
        op.create_table(
            "mall_express_company",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("code", sa.String(32), nullable=False),
            sa.Column("name", sa.String(64), nullable=False),
            sa.Column("logo_url", sa.String(512), nullable=False, server_default=""),
            sa.Column("tracking_url", sa.String(512), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            *_timestamps(),
            sa.UniqueConstraint("code", name="uq_mall_express_company_code"),
        )
        op.create_index("ix_mall_express_company_status", "mall_express_company", ["status"])

    if not _has_table("mall_delivery"):
        op.create_table(
            "mall_delivery",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("order_id", sa.String(64), nullable=False),
            sa.Column("company_code", sa.String(32), nullable=False, server_default=""),
            sa.Column("company_name", sa.String(64), nullable=False, server_default=""),
            sa.Column("tracking_no", sa.String(64), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="shipped"),
            sa.Column("shipped_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("operator_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("extra", sa.JSON(), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_mall_delivery_order_id", "mall_delivery", ["order_id"])
        op.create_index("ix_mall_delivery_tracking_no", "mall_delivery", ["tracking_no"])

    if not _has_table("mall_order_log"):
        op.create_table(
            "mall_order_log",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("order_id", sa.String(64), nullable=False),
            sa.Column("action", sa.String(32), nullable=False, server_default=""),
            sa.Column("content", sa.String(255), nullable=False, server_default=""),
            sa.Column("actor_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("actor_role", sa.String(16), nullable=False, server_default="system"),
            sa.Column("detail", sa.JSON(), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_mall_order_log_order_id", "mall_order_log", ["order_id"])

    if not _has_table("mall_selffetch_shop"):
        op.create_table(
            "mall_selffetch_shop",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("address", sa.String(255), nullable=False, server_default=""),
            sa.Column("phone", sa.String(32), nullable=False, server_default=""),
            sa.Column("business_hours", sa.String(128), nullable=False, server_default=""),
            sa.Column("lat", mysql.DECIMAL(10, 6), nullable=False, server_default="0.000000"),
            sa.Column("lng", mysql.DECIMAL(10, 6), nullable=False, server_default="0.000000"),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            *_timestamps(),
        )
        op.create_index("ix_mall_selffetch_shop_status", "mall_selffetch_shop", ["status"])

    if not _has_table("mall_selffetch_verifier"):
        op.create_table(
            "mall_selffetch_verifier",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("shop_id", sa.String(64), nullable=False),
            sa.Column("account_id", sa.String(64), nullable=False),
            sa.Column("verifier_no", sa.String(64), nullable=False),
            sa.Column("mobile", sa.String(32), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            *_timestamps(),
            sa.UniqueConstraint("shop_id", "account_id", name="uq_mall_selffetch_verifier_shop_account"),
            sa.UniqueConstraint("verifier_no", name="uq_mall_selffetch_verifier_verifier_no"),
        )
        op.create_index("ix_mall_selffetch_verifier_shop_id", "mall_selffetch_verifier", ["shop_id"])
        op.create_index("ix_mall_selffetch_verifier_account_id", "mall_selffetch_verifier", ["account_id"])

    if not _has_table("mall_verification"):
        op.create_table(
            "mall_verification",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("order_id", sa.String(64), nullable=False),
            sa.Column("shop_id", sa.String(64), nullable=False),
            sa.Column("verifier_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("code", sa.String(32), nullable=False, server_default=""),
            sa.Column("scene", sa.String(16), nullable=False, server_default="selffetch"),
            sa.Column("verified_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("note", sa.String(255), nullable=False, server_default=""),
            *_timestamps(),
            sa.UniqueConstraint("order_id", name="uq_mall_verification_order"),
        )
        op.create_index("ix_mall_verification_shop_id", "mall_verification", ["shop_id"])

    if not _has_table("mall_after_sale_log"):
        op.create_table(
            "mall_after_sale_log",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("request_id", sa.String(64), nullable=False),
            sa.Column("action", sa.String(32), nullable=False, server_default=""),
            sa.Column("operator_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("operator_role", sa.String(16), nullable=False, server_default="system"),
            sa.Column("note", sa.String(255), nullable=False, server_default=""),
            sa.Column("detail", sa.JSON(), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_mall_after_sale_log_request_id", "mall_after_sale_log", ["request_id"])

    if not _has_table("mall_refund_order"):
        op.create_table(
            "mall_refund_order",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("refund_no", sa.String(64), nullable=False),
            sa.Column("request_id", sa.String(64), nullable=False),
            sa.Column("order_id", sa.String(64), nullable=False),
            sa.Column("payment_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("account_id", sa.String(64), nullable=False, server_default=""),
            _money("amount"),
            sa.Column("channel", sa.String(32), nullable=False, server_default=""),
            sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
            sa.Column("failure_reason", sa.String(255), nullable=False, server_default=""),
            sa.Column("idempotency_key", sa.String(128), nullable=True, unique=True),
            sa.Column("channel_refund_no", sa.String(128), nullable=False, server_default=""),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("next_retry_at", mysql.DATETIME(fsp=3), nullable=True),
            sa.Column("raw_payload", sa.JSON(), nullable=True),
            *_timestamps(),
            sa.UniqueConstraint("refund_no", name="uq_mall_refund_order_no"),
        )
        op.create_index("ix_mall_refund_order_request_id", "mall_refund_order", ["request_id"])
        op.create_index("ix_mall_refund_order_order_id", "mall_refund_order", ["order_id"])
        op.create_index("ix_mall_refund_order_status", "mall_refund_order", ["status"])

    if not _has_table("mall_face_sheet_sender"):
        op.create_table(
            "mall_face_sheet_sender",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(64), nullable=False),
            sa.Column("mobile", sa.String(32), nullable=False, server_default=""),
            sa.Column("address", sa.String(255), nullable=False, server_default=""),
            sa.Column("company_code", sa.String(32), nullable=False, server_default=""),
            sa.Column("is_default", sa.Boolean(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            *_timestamps(),
        )
        op.create_index("ix_mall_face_sheet_sender_status", "mall_face_sheet_sender", ["status"])

    if not _has_table("mall_face_sheet_template"):
        op.create_table(
            "mall_face_sheet_template",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("company_code", sa.String(32), nullable=False),
            sa.Column("template_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("provider", sa.String(32), nullable=False, server_default="mock"),
            sa.Column("config", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            *_timestamps(),
            sa.UniqueConstraint("company_code", name="uq_mall_face_sheet_template_company"),
        )
        op.create_index("ix_mall_face_sheet_template_status", "mall_face_sheet_template", ["status"])

    if not _has_table("mall_printer"):
        op.create_table(
            "mall_printer",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("sn", sa.String(128), nullable=False, server_default=""),
            sa.Column("provider", sa.String(32), nullable=False, server_default="mock"),
            sa.Column("config_encrypted", sa.Text(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="on"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error", sa.String(255), nullable=False, server_default=""),
            sa.Column("last_test_at", mysql.DATETIME(fsp=3), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_mall_printer_status", "mall_printer", ["status"])

    if not _has_table("mall_print_log"):
        op.create_table(
            "mall_print_log",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("order_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("printer_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("kind", sa.String(16), nullable=False, server_default="print"),
            sa.Column("status", sa.String(16), nullable=False, server_default="success"),
            sa.Column("request_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("idempotency_key", sa.String(128), nullable=True, unique=True),
            sa.Column("error", sa.String(255), nullable=False, server_default=""),
            sa.Column("operator_id", sa.String(64), nullable=False, server_default=""),
            sa.Column("detail", sa.JSON(), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_mall_print_log_order_id", "mall_print_log", ["order_id"])
        op.create_index("ix_mall_print_log_status", "mall_print_log", ["status"])


def downgrade() -> None:
    for table in (
        "mall_print_log", "mall_printer", "mall_face_sheet_template", "mall_face_sheet_sender",
        "mall_refund_order", "mall_after_sale_log", "mall_verification", "mall_selffetch_verifier",
        "mall_selffetch_shop", "mall_order_log", "mall_delivery", "mall_express_company",
        "mall_freight_rule", "mall_freight_template",
    ):
        if _has_table(table):
            op.drop_table(table)
    for table, cols in {
        "order": ["deleted_at", "shipping_fee", "verification_status", "verification_code", "selffetch_shop_id", "delivery_type", "refund_status", "shipping_status", "order_source", "order_type"],
        "product": ["freight_template_id"],
        "mall_refund_request": ["reapplied_from", "evidence_images", "quantity", "return_tracking_no", "return_company_code"],
    }.items():
        for column in cols:
            if _has_column(table, column):
                op.drop_column(table, column)
