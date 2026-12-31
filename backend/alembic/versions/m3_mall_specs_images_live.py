"""m3_mall_specs_images_live：结构化规格、评价图片、直播与商品回收站。

Revision ID: m3_mall_specs_images_live
Revises: m2_mall_content
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "m3_mall_specs_images_live"
down_revision = "m2_mall_content"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=3),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(3)"),
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=3),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP(3)"),
        ),
    ]


def upgrade() -> None:
    op.add_column("product", sa.Column("deleted_at", mysql.DATETIME(fsp=3), nullable=True))
    op.add_column("product_sku", sa.Column("spec_value_ids", sa.JSON(), nullable=True))
    op.add_column(
        "product_sku", sa.Column("spec_value_text", sa.String(255), nullable=False, server_default="")
    )

    op.create_table(
        "mall_product_spec",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("product_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
        sa.UniqueConstraint("product_id", "name", name="uq_mall_product_spec_name"),
    )
    op.create_index("ix_mall_product_spec_product_id", "mall_product_spec", ["product_id"])
    op.create_index("ix_mall_product_spec_status", "mall_product_spec", ["status"])

    op.create_table(
        "mall_product_spec_value",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("spec_id", sa.String(64), nullable=False),
        sa.Column("product_id", sa.String(64), nullable=False),
        sa.Column("value", sa.String(128), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
        sa.UniqueConstraint("spec_id", "value", name="uq_mall_product_spec_value"),
    )
    op.create_index("ix_mall_product_spec_value_spec_id", "mall_product_spec_value", ["spec_id"])
    op.create_index("ix_mall_product_spec_value_product_id", "mall_product_spec_value", ["product_id"])
    op.create_index("ix_mall_product_spec_value_status", "mall_product_spec_value", ["status"])

    op.create_table(
        "mall_product_comment_image",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("review_id", sa.String(64), nullable=False),
        sa.Column("url", sa.String(1024), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index(
        "ix_mall_product_comment_image_review_id", "mall_product_comment_image", ["review_id"]
    )

    op.create_table(
        "mall_live_room",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(128), nullable=False),
        sa.Column("cover_url", sa.String(512), nullable=False, server_default=""),
        sa.Column("room_id", sa.String(128), nullable=False, server_default=""),
        sa.Column("room_url", sa.String(512), nullable=False, server_default=""),
        sa.Column("anchor_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("starts_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("ends_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index("ix_mall_live_room_status", "mall_live_room", ["status"])

    op.create_table(
        "mall_live_goods",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("room_id", sa.String(64), nullable=False),
        sa.Column("product_id", sa.String(64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
        sa.UniqueConstraint("room_id", "product_id", name="uq_mall_live_room_product"),
    )
    op.create_index("ix_mall_live_goods_room_id", "mall_live_goods", ["room_id"])
    op.create_index("ix_mall_live_goods_product_id", "mall_live_goods", ["product_id"])


def downgrade() -> None:
    op.drop_table("mall_live_goods")
    op.drop_table("mall_live_room")
    op.drop_table("mall_product_comment_image")
    op.drop_table("mall_product_spec_value")
    op.drop_table("mall_product_spec")
    op.drop_column("product_sku", "spec_value_text")
    op.drop_column("product_sku", "spec_value_ids")
    op.drop_column("product", "deleted_at")
