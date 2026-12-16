"""add webhook_delivery_logs table

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-12

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "webhook_delivery_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "webhook_id",
            sa.String(36),
            sa.ForeignKey("webhook_configs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("http_status", sa.Integer, nullable=True),
        sa.Column("duration_ms", sa.Integer, nullable=True),
        sa.Column("success", sa.Boolean, nullable=False, default=False),
        sa.Column("error_detail", sa.Text, nullable=True),
        sa.Column("payload_preview", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_wdl_webhook_id", "webhook_delivery_logs", ["webhook_id"])
    op.create_index("ix_wdl_tenant_id", "webhook_delivery_logs", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_wdl_tenant_id", "webhook_delivery_logs")
    op.drop_index("ix_wdl_webhook_id", "webhook_delivery_logs")
    op.drop_table("webhook_delivery_logs")
