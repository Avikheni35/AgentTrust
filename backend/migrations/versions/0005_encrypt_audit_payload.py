"""encrypt audit_events.payload column (json -> text for EncryptedJSON)

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-30

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0005'
down_revision: Union[str, None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        'audit_events',
        'payload',
        type_=sa.Text(),
        existing_type=sa.JSON(),
        postgresql_using='payload::text',
    )


def downgrade() -> None:
    op.alter_column(
        'audit_events',
        'payload',
        type_=sa.JSON(),
        existing_type=sa.Text(),
        postgresql_using='payload::json',
    )
