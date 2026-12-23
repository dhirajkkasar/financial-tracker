"""what is added to a goal every month, for its projection

Revision ID: c9e4a1b6d8f3
Revises: b8d3f0a5c7e2
Create Date: 2026-12-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c9e4a1b6d8f3"
down_revision: Union[str, Sequence[str], None] = "b8d3f0a5c7e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("goals", sa.Column("monthly_contribution_inr", sa.BigInteger(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("goals") as batch:
        batch.drop_column("monthly_contribution_inr")
