"""add latency_ms to audit_events

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-12

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("audit_events", sa.Column("latency_ms", sa.Integer, nullable=True))
    op.create_index("ix_audit_events_latency_ms", "audit_events", ["latency_ms"])


def downgrade() -> None:
    op.drop_index("ix_audit_events_latency_ms", "audit_events")
    op.drop_column("audit_events", "latency_ms")
