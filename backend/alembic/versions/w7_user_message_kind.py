"""w7_user_message_kind：user_message.kind 扩至 32 字符（W7 实机验证抓出的既有缺陷）

Revision ID: w7_user_message_kind
Revises: w1_sales_prompt_version
Create Date: 2026-12-27

`repurchase_remind` 为 17 字符，超出原 String(16) 限制——营销事件驱动路径
首次真实触达复购唤醒时由 worker 消费暴露（mall.notify.push_user_message）。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "w7_user_message_kind"
down_revision = "w1_sales_prompt_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("user_message", "kind", existing_type=sa.String(16), type_=sa.String(32), existing_nullable=False)


def downgrade() -> None:
    op.alter_column("user_message", "kind", existing_type=sa.String(32), type_=sa.String(16), existing_nullable=False)
