"""ITR-2 for AY 2025-26 (FY 2024-25).

A thin AY subclass of :class:`Itr2Builder`. The builder is registered so the
registry resolves the AY, but it can only emit once the official schema is
bundled at ``app/config/itr_schemas/AY2025-26/`` — until then ``build`` raises
``MissingItrSchemaError``, which the JSON service surfaces as a 422.
"""
from __future__ import annotations

from datetime import date

from app.engine.itr.builders.base import register_builder
from app.engine.itr.builders.itr2_ay2026 import Itr2Builder


@register_builder
class Itr2BuilderAY2025(Itr2Builder):
    """ITR-2 for AY 2025-26 (FY 2024-25)."""

    ay_label = "2025-26"
    assessment_year = "2025"
    filing_due_date = "2025-07-31"
    creation_floor = date(2025, 4, 1)
