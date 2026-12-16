"""add agent groups, group runs and inter-agent messages

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-12

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_groups",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("is_active", sa.Boolean, default=True, nullable=False),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_groups_tenant_id", "agent_groups", ["tenant_id"])

    op.create_table(
        "agent_group_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("group_id", sa.String(36), sa.ForeignKey("agent_groups.id"), nullable=False),
        sa.Column("agent_id", sa.String(36), sa.ForeignKey("agents.id"), nullable=False),
        sa.Column(
            "role",
            sa.Enum("coordinator", "specialist", name="group_member_role_enum"),
            default="specialist",
            nullable=False,
        ),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("group_id", "agent_id"),
    )
    op.create_index("ix_agent_group_members_group_id", "agent_group_members", ["group_id"])

    op.create_table(
        "group_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("group_id", sa.String(36), sa.ForeignKey("agent_groups.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("task", sa.Text, nullable=False),
        sa.Column("status", sa.String(50), default="running", nullable=False),
        sa.Column("final_answer", sa.Text, nullable=True),
        sa.Column("subtask_runs", sa.JSON, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_group_runs_tenant_id", "group_runs", ["tenant_id"])
    op.create_index("ix_group_runs_group_id", "group_runs", ["group_id"])

    op.create_table(
        "agent_messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("group_run_id", sa.String(36), sa.ForeignKey("group_runs.id"), nullable=False),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("from_agent_id", sa.String(36), nullable=True),
        sa.Column("from_agent_name", sa.String(255), nullable=True),
        sa.Column("to_agent_id", sa.String(36), nullable=True),
        sa.Column("to_agent_name", sa.String(255), nullable=True),
        sa.Column("message_type", sa.String(50), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("sequence", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_messages_group_run_id", "agent_messages", ["group_run_id"])
    op.create_index("ix_agent_messages_tenant_id", "agent_messages", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_messages_tenant_id", "agent_messages")
    op.drop_index("ix_agent_messages_group_run_id", "agent_messages")
    op.drop_table("agent_messages")
    op.drop_index("ix_group_runs_group_id", "group_runs")
    op.drop_index("ix_group_runs_tenant_id", "group_runs")
    op.drop_table("group_runs")
    op.drop_index("ix_agent_group_members_group_id", "agent_group_members")
    op.drop_table("agent_group_members")
    op.drop_index("ix_agent_groups_tenant_id", "agent_groups")
    op.drop_table("agent_groups")
    op.execute("DROP TYPE IF EXISTS group_member_role_enum")
