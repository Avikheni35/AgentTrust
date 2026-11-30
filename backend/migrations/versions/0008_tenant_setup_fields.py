"""add industry, setup_complete, company_size, timezone to tenants

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-30

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("industry", sa.String(100), nullable=True))
    op.add_column("tenants", sa.Column("setup_complete", sa.Boolean(), nullable=True, server_default=sa.false()))
    op.add_column("tenants", sa.Column("company_size", sa.String(50), nullable=True))
    op.add_column("tenants", sa.Column("timezone", sa.String(100), nullable=True, server_default="UTC"))


def downgrade() -> None:
    op.drop_column("tenants", "timezone")
    op.drop_column("tenants", "company_size")
    op.drop_column("tenants", "setup_complete")
    op.drop_column("tenants", "industry")
