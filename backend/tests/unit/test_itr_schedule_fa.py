"""Schedule FA — country-code lookup + the foreign-holding builder."""
from datetime import date

import pytest

from app.engine.itr.schedule_fa import (
    ForeignAssetRow,
    build_schedule_fa,
    calendar_year_window,
    country_code,
)


def test_us_is_two_because_one_is_canada():
    assert country_code("UNITED STATES OF AMERICA") == "2"
    assert country_code("united states of america") == "2"   # case-insensitive


def test_unknown_country_is_refused():
    with pytest.raises(ValueError):
        country_code("ATLANTIS")


def test_calendar_year_window_is_the_year_ending_in_the_fy():
    assert calendar_year_window("2025-26") == (date(2025, 1, 1), date(2025, 12, 31))


def test_fa_row_carries_every_required_field():
    fa = build_schedule_fa([ForeignAssetRow(
        country="UNITED STATES OF AMERICA", entity="Acme Inc",
        address="1 Example St, Wilmington", zip_code="19801",
        acquire_date="2023-05-10",
        initial=100_000.0, peak=150_000.0, closing=140_000.0,
        gross_paid=2_000.0, gross_proceeds=30_000.0,
    )], calendar_year=2025)
    row = fa["DtlsForeignEquityDebtInterest"][0]
    assert row == {
        "CountryName": "UNITED STATES OF AMERICA",
        "CountryCodeExcludingIndia": "2",
        "NameOfEntity": "Acme Inc",
        "AddressOfEntity": "1 Example St, Wilmington",
        "ZipCode": "19801",
        "NatureOfEntity": "LISTED FOREIGN COMPANY",
        "InterestAcquiringDate": "2023-05-10",
        "InitialValOfInvstmnt": 100_000,
        "PeakBalanceDuringPeriod": 150_000,
        "ClosingBalance": 140_000,
        "TotGrossAmtPaidCredited": 2_000,
        "TotGrossProceeds": 30_000,
    }


def test_fa_row_defaults_keep_the_schema_min_lengths_satisfied():
    fa = build_schedule_fa(
        [ForeignAssetRow(country="SINGAPORE", entity="Acme Pte")], calendar_year=2025
    )
    row = fa["DtlsForeignEquityDebtInterest"][0]
    assert row["AddressOfEntity"] and row["ZipCode"] and row["NatureOfEntity"]
    assert row["InterestAcquiringDate"] == "2025-01-01"


def test_no_rows_returns_none_so_the_builder_omits_the_schedule():
    assert build_schedule_fa([], calendar_year=2025) is None


@pytest.mark.parametrize("given, filed", [
    ("98109-5210", "98109"),    # ZIP+4, as Yahoo gives it: the form takes 8 characters
    (" 19801 ", "19801"),
    ("SW1A 2AA", "SW1A 2AA"),
    ("100-0001", "100-0001"),   # fits, and the hyphen is part of a Japanese code
    ("", "NA"),
])
def test_zip_code_fits_the_form(given, filed):
    fa = build_schedule_fa([ForeignAssetRow(
        country="UNITED STATES OF AMERICA", entity="Acme Inc", zip_code=given)], calendar_year=2025)
    assert fa["DtlsForeignEquityDebtInterest"][0]["ZipCode"] == filed
