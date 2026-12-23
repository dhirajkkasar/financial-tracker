"""more kinds of family info cards

Utilities, properties and employment were OTHER/IDENTITY cards told apart by their notes. They get their own
category, and the notes are free for real notes.

Revision ID: a7c2e9d4b6f1
Revises: f1b2c3d4e5a6
Create Date: 2026-12-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7c2e9d4b6f1"
down_revision: Union[str, Sequence[str], None] = "f1b2c3d4e5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW = ("EMPLOYER", "CARD", "LOAN", "PROPERTY", "VEHICLE", "UTILITY", "CONTACT", "DOCUMENT", "LINK")
_BY_NOTES = (   # old category, notes, new category
    ("IDENTITY", "Employment Details", "EMPLOYER"),
    ("OTHER", "Home Utilities Details", "UTILITY"),
    ("OTHER", "Property Details", "PROPERTY"),
)


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for value in _NEW:
                op.execute(f"ALTER TYPE importantdatacategory ADD VALUE IF NOT EXISTS '{value}'")
    for old, notes, new in _BY_NOTES:
        op.execute(sa.text(f"UPDATE important_data SET category = '{new}', notes = NULL "
                           f"WHERE category = '{old}' AND notes = '{notes}'"))


def downgrade() -> None:
    # the new values stay in the PostgreSQL type: it cannot drop one, and an unused one does no harm
    for old, notes, new in _BY_NOTES:
        op.execute(sa.text(f"UPDATE important_data SET category = '{old}', notes = '{notes}' WHERE category = '{new}'"))
    others = ", ".join(f"'{value}'" for value in _NEW)
    op.execute(sa.text(f"UPDATE important_data SET category = 'OTHER' WHERE category IN ({others})"))
