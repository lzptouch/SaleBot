"""drop_image_review_and_classify

按购物场景图像分析工具化要求，移除图像审核与图像分类：
1. 删除人工审核表 `image_reviewed`；
2. 删除分析主表 `image_analysis.is_business` 与 `confidence`（原分类标记与分类置信度）。

迁移幂等：先经 sa.inspect 检查表/列是否存在。

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d5e6f7a8b9c0"
down_revision: str | Sequence[str] | None = "c4d5e6f7a8b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "image_reviewed" in tables:
        op.drop_table("image_reviewed")
    if "image_analysis" in tables:
        cols = {col["name"] for col in inspector.get_columns("image_analysis")}
        for col_name in ("is_business", "confidence"):
            if col_name in cols:
                op.drop_column("image_analysis", col_name)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "image_analysis" in tables:
        cols = {col["name"] for col in inspector.get_columns("image_analysis")}
        if "confidence" not in cols:
            op.add_column("image_analysis", sa.Column("confidence", sa.Numeric(4, 3), nullable=True))
        if "is_business" not in cols:
            op.add_column("image_analysis", sa.Column("is_business", sa.Boolean(), nullable=True))
    if "image_reviewed" not in tables:
        op.create_table(
            "image_reviewed",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column("image_urls", sa.JSON(), nullable=True),
            sa.Column("image_base64s", sa.JSON(), nullable=True),
            sa.Column("trade_info", sa.JSON(), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("image_type", sa.String(64), nullable=False, server_default="已审核图像"),
            sa.Column("version", sa.BigInteger(), nullable=False, server_default="1"),
            sa.Column("image_fingerprint", sa.String(64), nullable=True, unique=True),
            sa.Column("created_by", sa.String(64), nullable=True),
            sa.Column("updated_by", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
            sa.Column("updated_at", sa.DateTime(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        )
