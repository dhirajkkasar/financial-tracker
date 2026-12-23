"""rough yearly income per kind: salary, rent, other

Revision ID: f3b7d4e9a1c6
Revises: e2a6c3d8f0b5
Create Date: 2026-12-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f3b7d4e9a1c6"
down_revision: Union[str, Sequence[str], None] = "e2a6c3d8f0b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "income_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("members.id"), nullable=False),
        sa.Column("fy_label", sa.String(10), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("amount_inr", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("member_id", "fy_label", "kind", name="uq_income_item"),
    )
    op.create_index("ix_income_items_member_id", "income_items", ["member_id"])


def downgrade() -> None:
    op.drop_index("ix_income_items_member_id", table_name="income_items")
    op.drop_table("income_items")
