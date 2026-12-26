"""mall_product_views

商品主档补「浏览量」列：`product.views`。

背景
----
商品主档此前只有金额与库存汇总口径（`price` / `min_price` / `stock` / `sales`），
其中 `sales` 是购买量（下单时按 SKU 维度累加已售，再由聚合同步回写 SPU）。
运营侧还缺一个「有多少人看过」的口径，浏览量与购买量必须分开看：
浏览量高购买量低说明主图或标题有问题，浏览量低购买量高说明入口太深。

因此新增独立列 `views`，由用户端商品详情接口每次访问 +1；
管理端查看详情不计数，避免运营自己刷新把数据刷脏。

迁移是纯新增列，幂等：列已存在则跳过。

Revision ID: a2b3c4d5e6f7
Revises: f1a2b3c4d5e6
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a2b3c4d5e6f7"
down_revision: str | Sequence[str] | None = "f1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "product" not in set(inspector.get_table_names()):
        return
    existing = {c["name"] for c in inspector.get_columns("product")}
    if "views" in existing:
        return
    op.add_column(
        "product",
        sa.Column("views", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "product" not in set(inspector.get_table_names()):
        return
    existing = {c["name"] for c in inspector.get_columns("product")}
    if "views" not in existing:
        return
    op.drop_column("product", "views")
