"""a revised ITR return is a copy beside the filed one

Revision ID: a7c1e5d3b9f2
Revises: f3b7d4e9a1c6
Create Date: 2026-12-25 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7c1e5d3b9f2"
down_revision: Union[str, Sequence[str], None] = "f3b7d4e9a1c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("itr_returns") as batch:
        batch.add_column(sa.Column("revision", sa.Integer(), nullable=False, server_default="0"))
        batch.drop_constraint("uq_itr_return_member_ay", type_="unique")
        batch.create_unique_constraint("uq_itr_return_member_ay_revision", ["member_id", "ay_label", "revision"])


def downgrade() -> None:
    op.execute("DELETE FROM itr_returns WHERE revision > 0")
    with op.batch_alter_table("itr_returns") as batch:
        batch.drop_constraint("uq_itr_return_member_ay_revision", type_="unique")
        batch.drop_column("revision")
        batch.create_unique_constraint("uq_itr_return_member_ay", ["member_id", "ay_label"])
