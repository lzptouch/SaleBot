"""m4_mall_ads：广告位与广告内容。

Revision ID: m4_mall_ads
Revises: m3_mall_specs_images_live
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "m4_mall_ads"
down_revision = "m3_mall_specs_images_live"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mall_ad_position",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("scene", sa.String(32), nullable=False, server_default="home"),
        sa.Column("width", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("height", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.UniqueConstraint("code", name="uq_mall_ad_position_code"),
    )
    op.create_index("ix_mall_ad_position_scene", "mall_ad_position", ["scene"])
    op.create_index("ix_mall_ad_position_status", "mall_ad_position", ["status"])

    op.create_table(
        "mall_ad",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("position_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("image_url", sa.String(512), nullable=False, server_default=""),
        sa.Column("link_type", sa.String(32), nullable=False, server_default=""),
        sa.Column("link_value", sa.String(255), nullable=False, server_default=""),
        sa.Column("starts_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("ends_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="on"),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
    )
    op.create_index("ix_mall_ad_position_id", "mall_ad", ["position_id"])
    op.create_index("ix_mall_ad_status", "mall_ad", ["status"])


def downgrade() -> None:
    op.drop_table("mall_ad")
    op.drop_table("mall_ad_position")
