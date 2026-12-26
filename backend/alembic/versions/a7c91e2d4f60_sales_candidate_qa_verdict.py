"""sales_candidate_qa_verdict

为 `sales_candidates` 增加抽样复核结论列。

注意：基线 revision（`0e0f4c986b39`）的 upgrade 是 `create_all(checkfirst=True)`，
新库执行基线时已经带上这三列；本 revision 通过检查列存在性保持幂等，
使新库与老库都能安全执行 `alembic upgrade head`。

Revision ID: a7c91e2d4f60
Revises: 0e0f4c986b39
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c91e2d4f60"
down_revision: str | Sequence[str] | None = "0e0f4c986b39"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def _new_columns() -> list[sa.Column]:
    return [
        sa.Column("qa_verdict", sa.String(16), nullable=True),
        sa.Column("qa_verdict_by", sa.String(64), nullable=True),
        sa.Column("qa_verdict_at", mysql.DATETIME(fsp=3), nullable=True),
    ]


def upgrade() -> None:
    existing = {col["name"] for col in sa.inspect(op.get_bind()).get_columns("sales_candidates")}
    for column in _new_columns():
        if column.name not in existing:
            op.add_column("sales_candidates", column)


def downgrade() -> None:
    existing = {col["name"] for col in sa.inspect(op.get_bind()).get_columns("sales_candidates")}
    for column in reversed(_new_columns()):
        if column.name in existing:
            op.drop_column("sales_candidates", column.name)
