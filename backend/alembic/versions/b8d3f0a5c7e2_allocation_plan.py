"""the household's target shares per asset class

Revision ID: b8d3f0a5c7e2
Revises: a7c2e9d4b6f1
Create Date: 2026-12-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b8d3f0a5c7e2"
down_revision: Union[str, Sequence[str], None] = "a7c2e9d4b6f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "allocation_plan",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("equity_pct", sa.Integer(), nullable=True),
        sa.Column("debt_pct", sa.Integer(), nullable=True),
        sa.Column("gold_pct", sa.Integer(), nullable=True),
        sa.Column("band_pts", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("allocation_plan")
