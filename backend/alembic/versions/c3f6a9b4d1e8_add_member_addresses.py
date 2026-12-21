"""add member_addresses

Revision ID: c3f6a9b4d1e8
Revises: b2e5f8a3c0d7
Create Date: 2026-12-21 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3f6a9b4d1e8"
down_revision: Union[str, Sequence[str], None] = "b2e5f8a3c0d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "member_addresses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("member_id", sa.Integer(), nullable=False),
        sa.Column("address", sa.String(length=255), nullable=False),
        sa.ForeignKeyConstraint(["member_id"], ["members.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("address"),
    )
    op.create_index(op.f("ix_member_addresses_member_id"), "member_addresses", ["member_id"], unique=False)


def downgrade() -> None:
    op.drop_table("member_addresses")
