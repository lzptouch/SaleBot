"""m10_account_lifecycle：账号注销申请与冷静期

Revision ID: m10_account_lifecycle
Revises: m9_mobile_auth
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "m10_account_lifecycle"
down_revision = "m9_mobile_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "account_deletion_request",
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("requested_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("scheduled_for", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("cancelled_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("completed_at", mysql.DATETIME(fsp=3), nullable=True),
        sa.Column("blocked_reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("last_error", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.PrimaryKeyConstraint("account_id"),
    )
    op.create_index("ix_account_deletion_request_status", "account_deletion_request", ["status"])
    op.create_index("ix_account_deletion_request_scheduled_for", "account_deletion_request", ["scheduled_for"])


def downgrade() -> None:
    op.drop_index("ix_account_deletion_request_scheduled_for", table_name="account_deletion_request")
    op.drop_index("ix_account_deletion_request_status", table_name="account_deletion_request")
    op.drop_table("account_deletion_request")
