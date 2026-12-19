"""
Static pre-computed parse results for use in unit and integration tests.

Shaped like real parser output; every identifier and amount is invented.
"""
from datetime import date

from app.importers.base import ImportResult, ParsedTransaction, ParsedFundSnapshot


# ---------------------------------------------------------------------------
# CAS (Mutual Fund Consolidated Account Statement)
# ---------------------------------------------------------------------------
PARSED_CAS = ImportResult(
    source="cas",
    transactions=[
        ParsedTransaction(
            source="cas",
            asset_name="HDFC Multi Cap Fund Direct Growth",
            asset_identifier="INF179KC1BS5",
            asset_type="MF",
            txn_type="SIP",
            date=date(2026, 1, 27),
            amount_inr=-1000.0,
            isin="INF179KC1BS5",
            txn_id="cas_0000000000000000000000000000000000000000000000000000000000000001",
        ),
        ParsedTransaction(
            source="cas",
            asset_name="Kotak Small Cap Fund - Direct Plan - Growth",
            asset_identifier="INF174K01KT2",
            asset_type="MF",
            txn_type="BUY",
            date=date(2026, 3, 9),
            amount_inr=-5000.0,
            isin="INF174K01KT2",
            txn_id="cas_0000000000000000000000000000000000000000000000000000000000000002",
        ),
        ParsedTransaction(
            source="cas",
            asset_name="UTI Nifty 50 Index Fund - Direct Plan",
            asset_identifier="INF789F01XA0",
            asset_type="MF",
            txn_type="BUY",
            date=date(2026, 1, 12),
            amount_inr=-2000.0,
            isin="INF789F01XA0",
            txn_id="cas_0000000000000000000000000000000000000000000000000000000000000003",
        ),
    ],
    snapshots=[
        ParsedFundSnapshot(
            isin="INF179KC1BS5",
            asset_name="HDFC Multi Cap Fund Direct Growth",
            date=date(2026, 3, 18),
            closing_units=1000.000,
            nav_price_inr=18.505,
            market_value_inr=18505.00,
            total_cost_inr=17000.00,
        ),
        ParsedFundSnapshot(
            isin="INF879O01027",
            asset_name="Parag Parikh Flexi Cap Fund - Direct Plan Growth (formerly Parag Parikh Long Term Value Fund)",
            date=date(2026, 3, 18),
            closing_units=500.000,
            nav_price_inr=89.3756,
            market_value_inr=44687.80,
            total_cost_inr=30000.00,
        ),
        ParsedFundSnapshot(
            isin="INF209K01UU3",
            asset_name="Aditya Birla Sun Life Money Manager Fund - Growth-Direct Plan",
            date=date(2026, 3, 18),
            closing_units=0.0,
            nav_price_inr=391.6409,
            market_value_inr=0.0,
            total_cost_inr=0.0,
        ),
    ],
    errors=[],
)


# ---------------------------------------------------------------------------
# PPF CSV (SBI PPF Account Statement — CSV format)
# 2 transactions from the minimal test CSV used in test_ppf_csv_parser.py
# txn_ids computed via _make_txn_id("10000000001", type, date, paise)
# ---------------------------------------------------------------------------
PARSED_PPF_CSV = ImportResult(
    source="ppf_csv",
    closing_valuation_inr=12543.0,
    closing_valuation_date=date(2026, 3, 25),
    transactions=[
        ParsedTransaction(
            source="ppf_csv",
            asset_name="PPF - SBI",
            asset_identifier="10000000001",
            asset_type="PPF",
            txn_type="CONTRIBUTION",
            date=date(2012, 10, 9),
            amount_inr=-10000.0,
            txn_id="ppf_csv_contrib_oct2012",
        ),
        ParsedTransaction(
            source="ppf_csv",
            asset_name="PPF - SBI",
            asset_identifier="10000000001",
            asset_type="PPF",
            txn_type="INTEREST",
            date=date(2013, 3, 31),
            amount_inr=543.0,
            txn_id="ppf_csv_interest_mar2013",
        ),
    ],
    errors=[],
)


# ---------------------------------------------------------------------------
# EPF (Employees Provident Fund passbook)
# First month plus interest txns from the 2024 passbook (31/03/2025).
# The smoke test (tests/smoke/test_epf_smoke.py) validates the full real parse.
# ---------------------------------------------------------------------------
PARSED_EPF = ImportResult(
    source="epf_pdf",
    closing_valuation_inr=0.0,
    closing_valuation_date=date(2026, 3, 24),
    transactions=[
        # Employee Share CONTRIBUTION — Apr-2025 (first row of 2025-2026 passbook)
        ParsedTransaction(
            source="epf_pdf",
            asset_name="EPF — ACME TEST (INDIA) PRIVATE LIMITED",
            asset_identifier="BGBNG00000000000000001",
            asset_type="EPF",
            txn_type="CONTRIBUTION",
            date=date(2025, 4, 30),
            amount_inr=-24000.0,
            txn_id="epf_0000000000000000000000000000000000000000000000000000000000000004",
            notes="Employee Share",
        ),
        # Employer Share CONTRIBUTION — Apr-2025
        ParsedTransaction(
            source="epf_pdf",
            asset_name="EPF — ACME TEST (INDIA) PRIVATE LIMITED",
            asset_identifier="BGBNG00000000000000001",
            asset_type="EPF",
            txn_type="CONTRIBUTION",
            date=date(2025, 4, 30),
            amount_inr=-22000.0,
            txn_id="epf_0000000000000000000000000000000000000000000000000000000000000005",
            notes="Employer Share",
        ),
        # Pension CONTRIBUTION — Apr-2025
        ParsedTransaction(
            source="epf_pdf",
            asset_name="EPF — ACME TEST (INDIA) PRIVATE LIMITED",
            asset_identifier="BGBNG00000000000000001",
            asset_type="EPF",
            txn_type="CONTRIBUTION",
            date=date(2025, 4, 30),
            amount_inr=-1250.0,
            txn_id="epf_0000000000000000000000000000000000000000000000000000000000000006",
            notes="Pension Contribution (EPS)",
        ),
        # Employee INTEREST — 31/03/2025 (from 2024-2025 passbook)
        ParsedTransaction(
            source="epf_pdf",
            asset_name="EPF — ACME TEST (INDIA) PRIVATE LIMITED",
            asset_identifier="BGBNG00000000000000001",
            asset_type="EPF",
            txn_type="INTEREST",
            date=date(2025, 3, 31),
            amount_inr=100000.0,
            txn_id="epf_0000000000000000000000000000000000000000000000000000000000000007",
            notes="Employee Interest",
        ),
        # Employer INTEREST — 31/03/2025
        ParsedTransaction(
            source="epf_pdf",
            asset_name="EPF — ACME TEST (INDIA) PRIVATE LIMITED",
            asset_identifier="BGBNG00000000000000001",
            asset_type="EPF",
            txn_type="INTEREST",
            date=date(2025, 3, 31),
            amount_inr=90000.0,
            txn_id="epf_0000000000000000000000000000000000000000000000000000000000000008",
            notes="Employer Interest",
        ),
        # EPS INTEREST — 31/03/2025 (always recorded even when 0)
        ParsedTransaction(
            source="epf_pdf",
            asset_name="EPF — ACME TEST (INDIA) PRIVATE LIMITED",
            asset_identifier="BGBNG00000000000000001",
            asset_type="EPF",
            txn_type="INTEREST",
            date=date(2025, 3, 31),
            amount_inr=0.0,
            txn_id="epf_0000000000000000000000000000000000000000000000000000000000000009",
            notes="EPS Interest",
        ),
    ],
    errors=[],
)
