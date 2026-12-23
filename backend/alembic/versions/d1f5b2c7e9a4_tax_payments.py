"""tax already paid towards a year

Revision ID: d1f5b2c7e9a4
Revises: c9e4a1b6d8f3
Create Date: 2026-12-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d1f5b2c7e9a4"
down_revision: Union[str, Sequence[str], None] = "c9e4a1b6d8f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tax_payments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("members.id"), nullable=False),
        sa.Column("fy_label", sa.String(10), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("reference", sa.String(100), nullable=True),
        sa.Column("amount_inr", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_tax_payments_member_id", "tax_payments", ["member_id"])


def downgrade() -> None:
    op.drop_index("ix_tax_payments_member_id", table_name="tax_payments")
    op.drop_table("tax_payments")
