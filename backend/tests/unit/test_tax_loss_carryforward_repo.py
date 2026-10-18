"""Carry-forward store: additive `upsert` vs idempotent `set_amount`."""
from app.models.tax_loss_carryforward import LossType
from app.repositories.tax_loss_carryforward_repo import TaxLossCarryForwardRepository


def test_set_amount_is_idempotent(db):
    repo = TaxLossCarryForwardRepository(db)
    a = repo.set_amount(1, "2025-26", LossType.STCL, 25_000.0, "2033-34", "2026-07-31")
    b = repo.set_amount(1, "2025-26", LossType.STCL, 25_000.0, "2033-34", "2026-07-31")
    assert a.id == b.id
    assert b.amount_inr == 25_000.0
    assert b.remaining_inr == 25_000.0
    assert b.date_of_filing == "2026-07-31"


def test_set_amount_replaces_a_prior_value(db):
    repo = TaxLossCarryForwardRepository(db)
    repo.set_amount(1, "2025-26", LossType.STCL, 25_000.0, "2033-34")
    row = repo.set_amount(1, "2025-26", LossType.STCL, 10_000.0, "2033-34")
    assert row.amount_inr == 10_000.0
    assert row.remaining_inr == 10_000.0


def test_set_amount_keeps_filing_date_when_not_supplied(db):
    repo = TaxLossCarryForwardRepository(db)
    repo.set_amount(1, "2025-26", LossType.LTCL, 5_000.0, "2033-34", "2026-07-31")
    row = repo.set_amount(1, "2025-26", LossType.LTCL, 5_000.0, "2033-34")
    assert row.date_of_filing == "2026-07-31"


def test_upsert_still_accumulates(db):
    repo = TaxLossCarryForwardRepository(db)
    repo.upsert(1, "2025-26", LossType.LTCL, 5_000.0, "2033-34")
    row = repo.upsert(1, "2025-26", LossType.LTCL, 5_000.0, "2033-34")
    assert row.amount_inr == 10_000.0


def test_delete_for_fy_removes_only_that_row(db):
    repo = TaxLossCarryForwardRepository(db)
    repo.set_amount(1, "2025-26", LossType.STCL, 1_000.0, "2033-34")
    repo.set_amount(1, "2024-25", LossType.STCL, 2_000.0, "2032-33")
    repo.delete_for_fy(1, "2025-26", LossType.STCL)
    assert repo.get(1, "2025-26", LossType.STCL) is None
    assert repo.get(1, "2024-25", LossType.STCL) is not None
