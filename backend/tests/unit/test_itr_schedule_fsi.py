"""Schedule FSI + Schedule TR1 — country-wise foreign income and its tax credit."""
from app.engine.itr.schedule_fsi import (
    ForeignIncomeRow,
    build_schedule_fsi,
    build_schedule_tr1,
    relief_for,
)


def test_relief_is_the_lower_of_foreign_and_indian_tax():
    assert relief_for(ForeignIncomeRow(
        country="UNITED STATES OF AMERICA", dividends=100_000.0,
        tax_paid_abroad=15_000.0, tax_payable_inr=30_000.0,
    )) == 15_000        # India charges more → foreign tax is fully creditable

    assert relief_for(ForeignIncomeRow(
        country="UNITED STATES OF AMERICA", dividends=100_000.0,
        tax_paid_abroad=45_000.0, tax_payable_inr=30_000.0,
    )) == 30_000        # India charges less → credit capped at the Indian tax


def test_fsi_row_reports_dividends_and_zeroes_the_other_heads():
    fsi = build_schedule_fsi([ForeignIncomeRow(
        country="UNITED STATES OF AMERICA", tin="123-45-6789",
        dividends=100_000.0, tax_paid_abroad=15_000.0, tax_payable_inr=30_000.0,
    )])
    row = fsi["ScheduleFSIDtls"][0]
    assert row["CountryName"] == "UNITED STATES OF AMERICA"
    assert row["CountryCodeExcludingIndia"] == "1"
    assert row["TaxIdentificationNo"] == "123-45-6789"
    assert row["IncFromSal"] == {
        "IncFrmOutsideInd": 0, "TaxPaidOutsideInd": 0,
        "TaxPayableinInd": 0, "TaxReliefinInd": 0,
    }
    assert row["IncFromHP"] == row["IncFromSal"]
    assert row["IncCapGain"] == row["IncFromSal"]
    assert row["IncOthSrc"] == {
        "IncFrmOutsideInd": 100_000, "TaxPaidOutsideInd": 15_000,
        "TaxPayableinInd": 30_000, "TaxReliefinInd": 15_000,
    }
    assert row["TotalCountryWise"] == row["IncOthSrc"]


def test_tr1_totals_and_the_dtaa_split():
    tr1 = build_schedule_tr1([
        ForeignIncomeRow(country="UNITED STATES OF AMERICA", dividends=100_000.0,
                         tax_paid_abroad=15_000.0, tax_payable_inr=30_000.0),
        ForeignIncomeRow(country="SINGAPORE", dividends=50_000.0,
                         tax_paid_abroad=8_000.0, tax_payable_inr=8_000.0,
                         relief_section="91"),
    ])
    assert tr1["TotalTaxPaidOutsideIndia"] == 23_000
    assert tr1["TotalTaxReliefOutsideIndia"] == 23_000
    assert tr1["TaxReliefOutsideIndiaDTAA"] == 15_000     # the US row (s.90)
    assert tr1["TaxReliefOutsideIndiaNotDTAA"] == 8_000   # the SG row (s.91)
    assert tr1["TaxPaidOutsideIndFlg"] == "YES"
    assert tr1["ScheduleTR"][0]["ReliefClaimedUsSection"] == "90"
    assert tr1["ScheduleTR"][1]["ReliefClaimedUsSection"] == "91"


def test_tr1_is_omitted_when_no_foreign_tax_was_paid():
    rows = [ForeignIncomeRow(
        country="UNITED STATES OF AMERICA", dividends=100_000.0,
        tax_paid_abroad=0.0, tax_payable_inr=30_000.0,
    )]
    assert build_schedule_tr1(rows) is None       # income discloses, but no credit
    assert build_schedule_fsi(rows) is not None


def test_tr1_is_omitted_when_india_charges_no_tax_on_the_income():
    # Tax was paid abroad, but the 87A rebate (say) leaves nothing for it to offset.
    rows = [ForeignIncomeRow(
        country="UNITED STATES OF AMERICA", dividends=100_000.0,
        tax_paid_abroad=15_000.0, tax_payable_inr=0.0,
    )]
    assert build_schedule_tr1(rows) is None
    assert build_schedule_fsi(rows)["ScheduleFSIDtls"][0]["IncOthSrc"] == {
        "IncFrmOutsideInd": 100_000, "TaxPaidOutsideInd": 15_000,
        "TaxPayableinInd": 0, "TaxReliefinInd": 0,
    }


def test_no_rows_means_no_schedules():
    assert build_schedule_fsi([]) is None
    assert build_schedule_tr1([]) is None


def test_unsupported_relief_section_is_refused():
    import pytest

    with pytest.raises(ValueError):
        build_schedule_tr1([ForeignIncomeRow(
            country="UNITED STATES OF AMERICA", dividends=1.0,
            tax_paid_abroad=1.0, tax_payable_inr=1.0, relief_section="89",
        )])
