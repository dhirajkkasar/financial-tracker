"""add date_of_filing to tax_loss_carryforwards

Revision ID: e7a1b2c3d4f5
Revises: c4f1a9b2d3e5
Create Date: 2026-10-18 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e7a1b2c3d4f5"
down_revision: Union[str, Sequence[str], None] = "c4f1a9b2d3e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tax_loss_carryforwards",
        sa.Column("date_of_filing", sa.String(length=10), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tax_loss_carryforwards", "date_of_filing")
