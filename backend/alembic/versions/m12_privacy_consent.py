"""m12_privacy_consent：隐私政策同意回执

Revision ID: m12_privacy_consent
Revises: m11_mobile_push
Create Date: 2027-01-02
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "m12_privacy_consent"
down_revision = "m11_mobile_push"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "privacy_consent_receipt",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(64), nullable=False),
        sa.Column("install_id", sa.String(128), nullable=False, server_default=""),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("accepted_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("source", sa.String(16), nullable=False, server_default="mobile"),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.Column("updated_at", mysql.DATETIME(fsp=3), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP(3)")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "version", "install_id", name="uq_privacy_consent_account_version_install"),
    )
    op.create_index("ix_privacy_consent_receipt_account_id", "privacy_consent_receipt", ["account_id"])


def downgrade() -> None:
    op.drop_index("ix_privacy_consent_receipt_account_id", table_name="privacy_consent_receipt")
    op.drop_table("privacy_consent_receipt")
