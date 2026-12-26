"""w2_service_quality：service_sessions 增加质检评分列（W2-1）

Revision ID: w2_service_quality
Revises: w7_outbox
Create Date: 2026-12-26

质检评分卡（quality.py::score_session）的确定性规则评分结果：
{score, items:[{rule, passed, detail}], rules_version, scored_at}
会话关闭后异步写入；已有评分跳过（幂等）。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "w2_service_quality"
down_revision = "w7_outbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("service_sessions", sa.Column("quality", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("service_sessions", "quality")
