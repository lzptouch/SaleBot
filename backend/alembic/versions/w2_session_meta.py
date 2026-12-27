"""w2_session_meta：service_sessions 增加会话扩展元数据列（W2-7）

Revision ID: w2_session_meta
Revises: w7_user_message_kind
Create Date: 2026-12-27

存放 Widget pre-chat 表单收集的访客资料等渠道扩展信息；
列名 session_meta 避开 SQLAlchemy 保留字 metadata。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "w2_session_meta"
down_revision = "w7_user_message_kind"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("service_sessions", sa.Column("session_meta", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("service_sessions", "session_meta")
