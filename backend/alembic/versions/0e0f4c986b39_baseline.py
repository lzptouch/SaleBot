"""baseline

Revision ID: 0e0f4c986b39
Revises:
Create Date: 2026-12-13 06:38:19.640572

"""
from collections.abc import Sequence

from alembic import op

from app.shared.db import Base


# revision identifiers, used by Alembic.
revision: str = "0e0f4c986b39"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """幂等基线：已有表不重建，新库按当前 ORM 元数据建表。"""
    Base.metadata.create_all(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind(), checkfirst=True)
