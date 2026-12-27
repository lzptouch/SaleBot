"""w1_sales_prompt_version：销售候选增加 prompt 版本归因列（W1-6）

Revision ID: w1_sales_prompt_version
Revises: w2_service_quality
Create Date: 2026-12-27

候选生成时绑定 prompt 版本（sales/actor@vN），漏斗按版本切片归因。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "w1_sales_prompt_version"
down_revision = "w2_service_quality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sales_candidates", sa.Column("prompt_version", sa.String(128), nullable=False, server_default=""))
    op.create_index("ix_sales_candidates_prompt_version", "sales_candidates", ["prompt_version"])


def downgrade() -> None:
    op.drop_index("ix_sales_candidates_prompt_version", table_name="sales_candidates")
    op.drop_column("sales_candidates", "prompt_version")
