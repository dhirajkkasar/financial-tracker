"""Foreign shares held in the calendar year must never be missed (Schedule FA)."""
from datetime import date
from types import SimpleNamespace

import pytest

from app.engine.itr.foreign_holdings import detect_foreign_holding
from app.engine.itr.schedule_fa import country_code
from app.schemas.itr_models import Form16SummaryIn, ReturnInput
from app.services.itr_assembler import assemble_draft

FY = "2025-26"   # Schedule FA window: calendar year 2025


def _t(day, type_, units, rupees, lot_id=None):
    sign = 1 if type_ in {"SELL", "SWITCH_OUT"} else -1
    return SimpleNamespace(
        id=f"{day}{type_}{units}", date=date.fromisoformat(day), type=type_,
        units=float(units), amount_inr=int(sign * rupees * 100), lot_id=lot_id,
    )


def _detect(*txns):
    return detect_foreign_holding(1, "ACME", "ACME", list(txns), FY)


# ── detection ─────────────────────────────────────────────────────────────────

def test_shares_held_all_year_with_no_activity_are_detected():
    h = _detect(_t("2023-03-01", "VEST", 10, 1_000))
    assert (h["units_opening"], h["units_closing"]) == (10, 10)
    assert h["initial_inr"] == 1_000
    assert h["first_acquired"] == "2023-03-01"


def test_shares_vested_and_sold_the_same_day_still_count_as_held():
    h = _detect(_t("2025-09-15", "VEST", 5, 500), _t("2025-09-15", "SELL", 5, 510))
    assert h["units_closing"] == 0
    assert h["gross_proceeds_inr"] == 510


def test_only_lots_still_held_in_the_window_count_toward_the_initial_value():
    h = _detect(
        _t("2023-03-01", "VEST", 10, 1_000), _t("2024-06-01", "SELL", 4, 800),
        _t("2025-03-01", "VEST", 5, 900),
    )
    assert h["units_opening"] == 6
    assert h["units_closing"] == 11
    assert h["initial_inr"] == 600 + 900


def test_shares_sold_before_the_calendar_year_are_not_reported():
    assert _detect(_t("2023-03-01", "VEST", 5, 500), _t("2024-12-31", "SELL", 5, 600)) is None


def test_shares_bought_after_the_calendar_year_belong_to_the_next_return():
    # 2026-01..03 is inside FY 2025-26 but outside the calendar-year window.
    assert _detect(_t("2026-03-16", "VEST", 5, 500)) is None


# ── country codes ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, code", [
    ("UNITED STATES OF AMERICA", "2"),   # 1 is Canada
    ("CANADA", "1"),
    ("RUSSIA", "8"),                     # 7 is Kazakhstan
    ("united kingdom", "44"),
    ("SOUTH KOREA", "82"),
])
def test_country_codes_follow_the_official_list(name, code):
    assert country_code(name) == code


# ── assembly ──────────────────────────────────────────────────────────────────

HOLDING = {
    "asset_id": 1, "name": "ACME", "identifier": "ACME",
    "units_opening": 10.0, "units_closing": 10.0, "first_acquired": "2023-03-01",
    "initial_inr": 1_000.0, "gross_proceeds_inr": 0.0,
}
EMPTY = {"stcg": {"assets": []}, "ltcg": {"assets": []}, "interest": {"assets": []}}


def _draft(holdings, **kw):
    inp = ReturnInput(
        member_id=1, fy_label=FY, ay_label="2026-27",
        salary=[Form16SummaryIn(gross_salary=1_000_000.0)], **kw,
    )
    return assemble_draft(inp, EMPTY, foreign_holdings=holdings)


def test_an_unsold_holding_forces_itr2_and_blocks_generation():
    d = _draft([HOLDING])
    assert d.form == "ITR2"
    assert any("ACME" in b and "Schedule FA" in b for b in d.blockers)
    assert set(d.blockers) <= set(d.warnings)


def test_complete_details_clear_the_block_and_take_known_facts_from_the_portfolio():
    d = _draft([HOLDING], foreign={"fa_asset_overrides": [{
        "asset": "ACME", "entity": "Acme Inc", "peak": 2_000.0, "closing": 1_800.0,
    }]})
    assert d.blockers == []
    row = d.foreign_assets[0]
    assert row["entity"] == "Acme Inc"
    assert row["initial"] == 1_000.0
    assert row["acquire_date"] == "2023-03-01"


@pytest.mark.parametrize("missing", [{"peak": 2_000.0}, {"closing": 1_800.0}])
def test_a_holding_with_an_incomplete_row_stays_blocked(missing):
    d = _draft([HOLDING], foreign={"fa_asset_overrides": [{"asset": "ACME", **missing}]})
    assert any("ACME" in b for b in d.blockers)


def test_a_foreign_dividend_with_no_foreign_asset_is_blocked():
    d = _draft([], foreign={"dividends": 147.0})
    assert any("dividend" in b.lower() for b in d.blockers)


def test_non_residents_do_not_owe_schedule_fa():
    assert _draft([HOLDING], residential_status="NRI").blockers == []


def test_a_row_without_the_company_address_is_flagged():
    row = {"asset": "ACME", "entity": "Acme Inc", "peak": 2_000.0, "closing": 1_800.0}
    flagged = _draft([HOLDING], foreign={"fa_asset_overrides": [row]})
    assert any("Acme Inc" in w and "address" in w for w in flagged.warnings)
    full = {**row, "address": "1 Example St", "zip_code": "19801"}
    assert not any("Schedule FA" in w for w in _draft([HOLDING], foreign={"fa_asset_overrides": [full]}).warnings)
