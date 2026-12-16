"""add webhook_configs table

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-12

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "webhook_configs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("provider", sa.String(50), default="generic", nullable=False),
        sa.Column("events", sa.JSON, nullable=True),
        sa.Column("is_active", sa.Boolean, default=True, nullable=False),
        sa.Column("secrets", sa.Text, nullable=True),  # EncryptedJSON stored as Text
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_webhook_configs_tenant_id", "webhook_configs", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_webhook_configs_tenant_id", "webhook_configs")
    op.drop_table("webhook_configs")
