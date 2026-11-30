"""add external_agents table

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-30

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "external_agents",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("endpoint_url", sa.String(1000), nullable=True),
        sa.Column("callback_url", sa.String(1000), nullable=True),
        sa.Column("callback_secret", sa.String(64), nullable=True),
        sa.Column("auth_type", sa.String(50), nullable=True, server_default="bearer"),
        sa.Column("auth_config", sa.Text(), nullable=True),
        sa.Column("risk_class", sa.String(50), nullable=True, server_default="medium"),
        sa.Column("is_active", sa.Boolean(), nullable=True, server_default=sa.true()),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_external_agents_tenant_id", "external_agents", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_external_agents_tenant_id", table_name="external_agents")
    op.drop_table("external_agents")
