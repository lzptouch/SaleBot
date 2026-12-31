"""m2_mall_content：品牌供应商、文章政策、装修活动、热搜与文件台账。

Revision ID: m2_mall_content
Revises: m1_mall_member_recharge
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "m2_mall_content"
down_revision = "m1_mall_member_recharge"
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
    op.add_column("product", sa.Column("brand_id", sa.String(64), nullable=False, server_default=""))
    op.add_column("product", sa.Column("supplier_id", sa.String(64), nullable=False, server_default=""))
    op.add_column("product", sa.Column("tags", sa.JSON(), nullable=True))
    op.add_column("product", sa.Column("video_url", sa.String(512), nullable=False, server_default=""))
    op.add_column("product", sa.Column("is_new", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("product", sa.Column("is_best", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("product", sa.Column("is_like", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("product", sa.Column("virtual_sales", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("product", sa.Column("virtual_views", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_product_brand_id", "product", ["brand_id"])
    op.create_index("ix_product_supplier_id", "product", ["supplier_id"])

    op.create_table(
        "mall_brand",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("logo", sa.String(512), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
        sa.UniqueConstraint("name", name="uq_mall_brand_name"),
    )
    op.create_index("ix_mall_brand_status", "mall_brand", ["status"])

    op.create_table(
        "mall_supplier",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("contact", sa.String(64), nullable=False, server_default=""),
        sa.Column("phone", sa.String(32), nullable=False, server_default=""),
        sa.Column("address", sa.String(255), nullable=False, server_default=""),
        sa.Column("remark", sa.String(255), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
    )
    op.create_index("ix_mall_supplier_status", "mall_supplier", ["status"])

    op.create_table(
        "mall_article",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(128), nullable=False),
        sa.Column("category", sa.String(32), nullable=False, server_default="news"),
        sa.Column("cover_url", sa.String(512), nullable=False, server_default=""),
        sa.Column("summary", sa.String(500), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("published_at", mysql.DATETIME(fsp=3), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_mall_article_category", "mall_article", ["category"])
    op.create_index("ix_mall_article_status", "mall_article", ["status"])

    op.create_table(
        "mall_policy",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("title", sa.String(128), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
        sa.UniqueConstraint("type", name="uq_mall_policy_type"),
    )

    op.create_table(
        "mall_decoration",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("scene", sa.String(32), nullable=False, server_default="home"),
        sa.Column("title", sa.String(128), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index("ix_mall_decoration_scene", "mall_decoration", ["scene"])
    op.create_index("ix_mall_decoration_status", "mall_decoration", ["status"])

    op.create_table(
        "mall_decoration_item",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("decoration_id", sa.String(64), nullable=False),
        sa.Column("type", sa.String(32), nullable=False, server_default="banner"),
        sa.Column("title", sa.String(128), nullable=False, server_default=""),
        sa.Column("image_url", sa.String(512), nullable=False, server_default=""),
        sa.Column("link_type", sa.String(32), nullable=False, server_default=""),
        sa.Column("link_value", sa.String(255), nullable=False, server_default=""),
        sa.Column("config", sa.JSON(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
    )
    op.create_index("ix_mall_decoration_item_decoration_id", "mall_decoration_item", ["decoration_id"])
    op.create_index("ix_mall_decoration_item_status", "mall_decoration_item", ["status"])

    op.create_table(
        "mall_activity_area",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(128), nullable=False),
        sa.Column("subtitle", sa.String(255), nullable=False, server_default=""),
        sa.Column("image_url", sa.String(512), nullable=False, server_default=""),
        sa.Column("starts_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("ends_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
    )
    op.create_index("ix_mall_activity_area_status", "mall_activity_area", ["status"])

    op.create_table(
        "mall_activity_area_item",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("area_id", sa.String(64), nullable=False),
        sa.Column("product_id", sa.String(64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
        sa.UniqueConstraint("area_id", "product_id", name="uq_mall_activity_area_product"),
    )
    op.create_index("ix_mall_activity_area_item_area_id", "mall_activity_area_item", ["area_id"])
    op.create_index("ix_mall_activity_area_item_product_id", "mall_activity_area_item", ["product_id"])

    op.create_table(
        "mall_hot_search",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("keyword", sa.String(64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
        *_timestamps(),
        sa.UniqueConstraint("keyword", name="uq_mall_hot_search_keyword"),
    )
    op.create_index("ix_mall_hot_search_status", "mall_hot_search", ["status"])

    op.create_table(
        "mall_file_category",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
        sa.UniqueConstraint("name", name="uq_mall_file_category_name"),
    )

    op.create_table(
        "mall_file",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("category_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_path", sa.String(512), nullable=False, server_default=""),
        sa.Column("url", sa.String(1024), nullable=False, server_default=""),
        sa.Column("mime", sa.String(128), nullable=False, server_default=""),
        sa.Column("size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("uploader_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        *_timestamps(),
    )
    op.create_index("ix_mall_file_category_id", "mall_file", ["category_id"])
    op.create_index("ix_mall_file_status", "mall_file", ["status"])
    op.create_index("ix_mall_file_uploader_id", "mall_file", ["uploader_id"])


def downgrade() -> None:
    op.drop_table("mall_file")
    op.drop_table("mall_file_category")
    op.drop_table("mall_hot_search")
    op.drop_table("mall_activity_area_item")
    op.drop_table("mall_activity_area")
    op.drop_table("mall_decoration_item")
    op.drop_table("mall_decoration")
    op.drop_table("mall_policy")
    op.drop_table("mall_article")
    op.drop_table("mall_supplier")
    op.drop_table("mall_brand")
    op.drop_index("ix_product_supplier_id", table_name="product")
    op.drop_index("ix_product_brand_id", table_name="product")
    for column in (
        "virtual_views",
        "virtual_sales",
        "is_like",
        "is_best",
        "is_new",
        "video_url",
        "tags",
        "supplier_id",
        "brand_id",
    ):
        op.drop_column("product", column)
