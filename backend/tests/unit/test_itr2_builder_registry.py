"""ITR-2 builder registry: AY parametrisation + schema-gated AY 2025-26."""
from datetime import date

import pytest

from app.engine.itr.builders import get_builder
from app.engine.itr.builders import itr2_ay2026 as ay2026_mod
from app.engine.itr.schema_loader import MissingItrSchemaError, load_itr_schema
from app.schemas.itr_models import ReturnInput
from app.services.itr_assembler import ReturnDraft


def _input():
    return ReturnInput(
        member_id=1, fy_label="2024-25", ay_label="2025-26",
        pan="ABCPE1234F", name="Test Taxpayer",
    )


def _draft():
    return ReturnDraft(
        member_id=1, fy_label="2024-25", ay_label="2025-26", form="ITR2",
        form_reasons=[], salary_taxable=0.0,
        buckets={"other_interest": 10_000.0, "dividends": 5_000.0},
        gross={}, tax={}, schedule_112a={}, setoff={}, carryforward={},
        cyl={}, warnings=[],
    )


def test_registry_resolves_both_ays():
    assert get_builder("ITR-2", "2026-27").ay_label == "2026-27"
    assert get_builder("ITR-2", "2025-26").ay_label == "2025-26"


def test_ay2025_metadata_is_distinct_from_ay2026():
    b = get_builder("ITR-2", "2025-26")
    assert b.assessment_year == "2025"
    assert b.filing_due_date == "2025-07-31"
    assert b.creation_floor == date(2025, 4, 1)


def test_ay2025_refuses_to_emit_without_the_bundled_schema():
    with pytest.raises(MissingItrSchemaError):
        get_builder("ITR-2", "2025-26").build(_draft(), _input())


def test_ay2025_builder_requests_its_own_schema(monkeypatch):
    """Wiring guard: the subclass asks for AY 2025-26's schema and stamps its own
    AY/filing-date/creation-floor — proven with the AY 2026-27 schema as a stand-in
    (the real AY 2025-26 file is not bundled offline)."""
    calls: list[tuple[str, str]] = []

    def _spy(ay_label, form="ITR-2"):
        calls.append((ay_label, form))
        return load_itr_schema("2026-27", form)

    monkeypatch.setattr(ay2026_mod, "load_itr_schema", _spy)
    doc = get_builder("ITR-2", "2025-26").build(
        _draft(), _input(), generated_on=date(2025, 6, 1)
    )
    body = doc["ITR"]["ITR2"]
    assert calls == [("2025-26", "ITR-2")]
    assert body["Form_ITR2"]["AssessmentYear"] == "2025"
    assert body["PartA_GEN1"]["FilingStatus"]["ItrFilingDueDate"] == "2025-07-31"
    assert body["CreationInfo"]["JSONCreationDate"] == "2025-06-01"
