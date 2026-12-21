"""Fund tax follows what the fund holds, not that it is a "mutual fund".

Expected values are from the ICICI Prudential AMC tax reckoner for FY 2026-27, which cites
s.76(5)(b) of the Income-tax Act 2025. The old definition (at most 35% in Indian shares)
applied to sales before 1 April 2025. Real bundled config and scheme list; no holdings.
"""
from datetime import date
from pathlib import Path

import pytest

from app.engine.mf_classifier import fund_tax_class
from app.engine.tax_engine import TaxRuleResolver

RULES = TaxRuleResolver(Path("app/config/tax_rates"))
AFTER, BEFORE = date(2023, 6, 1), date(2023, 3, 1)       # around 1 April 2023
SP500, US_FOF, NIFTY50, LIQUID = "INF247L01AG2", "INF959L01FV0", "INF789F01XA0", "INF789F1AD46"
GOLD_ETF = "INF204KB17I5"


def rule(fy, isin, cls="EQUITY", bought=AFTER, type_="MF"):
    r = RULES.resolve(fy, type_, asset_class=cls, isin=isin, buy_date=bought)
    return r.stcg_days, r.stcg_rate_pct, r.ltcg_rate_pct, r.ltcg_exempt_eligible


@pytest.mark.parametrize("fy", ["2025-26", "2026-27", "2027-28"])
@pytest.mark.parametrize("isin", [SP500, US_FOF])
@pytest.mark.parametrize("bought", [BEFORE, AFTER])
def test_overseas_funds_are_long_term_after_two_years_without_the_exemption(fy, isin, bought):
    assert rule(fy, isin, bought=bought) == (730, None, 12.5, False)


@pytest.mark.parametrize("isin", [SP500, US_FOF])
def test_overseas_units_bought_after_april_2023_and_sold_before_april_2025_were_slab_taxed(isin):
    assert rule("2024-25", isin) == (730, None, None, False)
    assert rule("2024-25", isin, bought=BEFORE) == (730, None, 12.5, False)


def test_funds_holding_indian_shares_keep_the_equity_rates():
    assert rule("2026-27", NIFTY50) == (365, 20.0, 12.5, True)


def test_debt_funds_bought_after_april_2023_stay_slab_taxed():
    assert rule("2026-27", LIQUID, cls="DEBT") == (730, None, None, False)


def test_gold_etf_is_long_term_after_one_year_but_physical_gold_after_two():
    assert rule("2026-27", GOLD_ETF, cls="GOLD", type_="GOLD") == (365, None, 12.5, False)
    assert rule("2026-27", "MyCoins", cls="GOLD", type_="GOLD") == (730, None, 12.5, False)
    assert rule("2024-25", GOLD_ETF, cls="GOLD", type_="GOLD") == (365, None, None, False)


@pytest.mark.parametrize("category,name,expected", [
    ("Other Scheme - Index Funds", "Motilal Oswal S&P 500 Index Fund", "NON_EQUITY"),
    ("Other Scheme - FoF Domestic", "Mirae Asset NYSE FANG + ETF Fund of Fund", "NON_EQUITY"),
    ("Other Scheme - FoF Domestic", "Nippon India Gold Savings Fund", "NON_EQUITY"),
    ("Equity Scheme - Sectoral/ Thematic", "ICICI Prudential US Bluechip Equity Fund", "NON_EQUITY"),
    ("Equity Scheme - Sectoral/ Thematic", "Franklin Asian Equity Fund", "NON_EQUITY"),
    ("Other Scheme - FoF Overseas", "HSBC Brazil Fund", "NON_EQUITY"),
    ("Other Scheme - Other  ETFs", "Motilal Oswal Nasdaq 100 ETF", "NON_EQUITY_LISTED"),
    ("Other Scheme - Other  ETFs", "Tata Silver Exchange Traded Fund", "NON_EQUITY_LISTED"),
    ("Other Scheme - Other  ETFs", "ANGEL ONE SILVER ETF FOF", "NON_EQUITY"),
    ("Other Scheme - FoF Overseas", "DSP US Specific Debt Passive FoF", "DEBT"),
    ("Other Scheme - FoF Overseas", "Bandhan US Treasury Bond 0-1 year specific Debt Passive FOF", "DEBT"),
    # Indian shares, whatever the name or category suggests
    ("Other Scheme - Other  ETFs", "Kotak MSCI India ETF", None),
    ("Other Scheme - FoF Overseas", "Mirae Asset BSE India Defence ETF FOF", None),
    ("Other Scheme - Index Funds", "Edelweiss MSCI India Domestic & World Healthcare 45 Index Fund", None),
    ("Other Scheme - Index Funds", "UTI Nifty 50 Index Fund", None),
    ("Equity Scheme - Flexi Cap Fund", "Parag Parikh Flexi Cap Fund", None),
    ("Debt Scheme - Liquid Fund", "UTI Liquid Fund", None),
    ("Income", "Aditya Birla Sun Life Fixed Maturity Plan - Series US (100 days)", None),
])
def test_what_a_fund_holds_is_read_from_the_official_scheme_list(category, name, expected):
    assert fund_tax_class(category, name) == expected
