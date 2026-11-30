"""add checkpoints table

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-30

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "checkpoints",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("external_agent_id", sa.String(36), nullable=True),
        sa.Column("action", sa.String(255), nullable=False),
        sa.Column("action_data", sa.Text(), nullable=True),
        sa.Column("user_email", sa.String(255), nullable=True),
        sa.Column("user_role", sa.String(100), nullable=True),
        sa.Column("user_department", sa.String(100), nullable=True),
        sa.Column("decision", sa.String(50), nullable=True, server_default="pending"),
        sa.Column("policy_id", sa.String(36), nullable=True),
        sa.Column("policy_name", sa.String(255), nullable=True),
        sa.Column("approver_role", sa.String(100), nullable=True),
        sa.Column("deny_reason", sa.Text(), nullable=True),
        sa.Column("approval_task_id", sa.String(36), nullable=True),
        sa.Column("callback_sent", sa.Boolean(), nullable=True, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["external_agent_id"], ["external_agents.id"]),
        sa.ForeignKeyConstraint(["approval_task_id"], ["approval_tasks.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_checkpoints_tenant_id", "checkpoints", ["tenant_id"])
    op.create_index("ix_checkpoints_external_agent_id", "checkpoints", ["external_agent_id"])


def downgrade() -> None:
    op.drop_index("ix_checkpoints_external_agent_id", table_name="checkpoints")
    op.drop_index("ix_checkpoints_tenant_id", table_name="checkpoints")
    op.drop_table("checkpoints")
