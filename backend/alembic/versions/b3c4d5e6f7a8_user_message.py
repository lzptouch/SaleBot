"""user_message

新增用户级消息表：系统向单个用户推送的消息（如每日热销商品推荐）。

背景
----
系统原有的 `system_notice` 表是**全站公告**：没有 `account_id`，运营在管理端发布后所有用户可见。
但「向用户推送前一天销售最好的商品」是**按用户维度**的消息 —— 需要回答两个问题：
「哪些消息是推给我的」「读没读过」。`system_notice` 两个都答不了，塞个人推送进去会导致
「一个用户看到别人该看的推送」，或退化成按用户复制 N 条公告。

因此新增独立表 `user_message`：
- `account_id`：目标用户，带索引
- `kind`：消息类型（`hot_product` 热销推送 / `system` 系统消息），预留扩展
- `payload`：结构化数据（热销商品列表等），与 `content`（人可读正文）分开
- `read_at`：已读时间，空表示未读
- `published_at`：发布时间

迁移是纯建表，幂等：表已存在则跳过。

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision: str = "b3c4d5e6f7a8"
down_revision: str | Sequence[str] | None = "a2b3c4d5e6f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "user_message" in set(inspector.get_table_names()):
        return
    op.create_table(
        "user_message",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), nullable=False, index=True),
        sa.Column("kind", sa.String(16), nullable=False, server_default="hot_product", index=True),
        sa.Column("title", sa.String(128), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="published", index=True),
        sa.Column("read_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("published_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("created_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), server_default=sa.text("CURRENT_TIMESTAMP(3)")),
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "user_message" not in set(inspector.get_table_names()):
        return
    op.drop_table("user_message")
