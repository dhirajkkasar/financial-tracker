"""missing statements put off until a day

Revision ID: e2a6c3d8f0b5
Revises: d1f5b2c7e9a4
Create Date: 2026-12-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e2a6c3d8f0b5"
down_revision: Union[str, Sequence[str], None] = "d1f5b2c7e9a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "statement_reminders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("members.id"), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("hidden_until", sa.Date(), nullable=False),
        sa.UniqueConstraint("member_id", "kind", name="uq_statement_reminder"),
    )


def downgrade() -> None:
    op.drop_table("statement_reminders")
