"""Rule 115 TT Buy conversion: month selection, fallback, override, refusal."""
from datetime import date
from pathlib import Path

import pytest
import yaml

from app.engine.itr.fx import (
    DEFAULT_FX_PATH,
    MissingFxRateError,
    convert_inr,
    load_ttbr,
    rule115_rate,
    ttbr_rate,
)


@pytest.fixture
def table(tmp_path: Path) -> Path:
    path = tmp_path / "sbi_ttbr.yaml"
    path.write_text(yaml.safe_dump({"rates": {"USD": {
        "2025-01": 86.00,
        "2025-03": 87.00,
        "2025-06": 85.50,
    }}}))
    return path


def test_rate_is_the_months_entry(table):
    assert ttbr_rate("USD", date(2025, 3, 17), path=table) == 87.00


def test_a_month_with_no_entry_falls_back_to_the_earlier_month(table):
    # Nothing for February → the January rate is the closest earlier month.
    assert ttbr_rate("USD", date(2025, 2, 10), path=table) == 86.00


def test_a_month_after_the_last_entry_uses_the_last_entry(table):
    assert ttbr_rate("USD", date(2025, 12, 31), path=table) == 85.50


def test_rule115_uses_the_month_preceding_the_transfer(table):
    # A June transfer converts at the May rate; May is absent → April → March 87.00.
    assert rule115_rate("USD", date(2025, 6, 15), path=table) == 87.00
    # A January transfer looks back to December, which has no entry → refused.
    with pytest.raises(MissingFxRateError):
        rule115_rate("USD", date(2025, 1, 15), path=table)


def test_a_missing_currency_is_refused(table):
    with pytest.raises(MissingFxRateError):
        ttbr_rate("EUR", date(2025, 6, 1), path=table)


def test_convert_inr_uses_the_ttbr_and_honours_an_override(table):
    assert convert_inr(1_000.0, "USD", date(2025, 6, 1), path=table) == 85_500.0
    assert convert_inr(
        1_000.0, "USD", date(2025, 6, 1), override=90.0, path=table
    ) == 90_000.0


def test_convert_inr_passes_rupees_through(table):
    assert convert_inr(5_000.0, "INR", date(2025, 6, 1), path=table) == 5_000.0


def test_capital_gains_mode_uses_the_preceding_month(table):
    assert convert_inr(
        100.0, "USD", date(2025, 6, 15), capital_gains=True, path=table
    ) == 8_700.0     # March rate 87.00 (May/April absent)


# ── the shipped table ─────────────────────────────────────────────────────────

def test_shipped_table_is_empty_and_well_formed():
    # No rate is bundled: the app refuses to guess one, and the user populates it.
    assert load_ttbr(DEFAULT_FX_PATH) == {}


def test_shipped_table_ctx_refusal_is_actionable():
    with pytest.raises(MissingFxRateError) as err:
        ttbr_rate("USD", date(2025, 6, 1), path=DEFAULT_FX_PATH)
    assert "sbi_ttbr.yaml" in str(err.value)
    assert "fx_rate" in str(err.value)
