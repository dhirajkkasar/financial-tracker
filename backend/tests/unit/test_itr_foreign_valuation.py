"""Schedule FA peak/closing values worked out from daily units, prices and SBI rates."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.engine.itr.foreign_valuation import MarketHistory, parse_sbi_rates, value_holding

FY = "2025-26"                       # window: calendar year 2025
D = date.fromisoformat


def _t(day, type_, units):
    return SimpleNamespace(id=f"{day}{type_}{units}", date=D(day), type=type_, units=float(units),
                           amount_inr=100, lot_id=None)


def _days(value, **changes):
    """``value`` every day from Dec 2024 to Dec 2025, with later overrides by date."""
    out = {D("2024-12-20") + timedelta(days=i): value for i in range(377)}
    return out | {D(k.replace("_", "-")[1:]): v for k, v in changes.items()}


def _value(txns, closes=None, rates=None, **kw):
    return value_holding(txns, FY, MarketHistory(closes=closes or _days(10.0), **kw), rates or _days(80.0))


def test_peak_is_the_best_day_in_rupees_not_in_dollars():
    v = _value([_t("2024-01-01", "BUY", 10)],
               closes=_days(10.0, d2025_03_03=12.0, d2025_06_02=11.9),
               rates=_days(80.0, d2025_06_02=90.0))
    assert (v.peak_inr, v.peak_on) == (10 * 11.9 * 90, D("2025-06-02"))
    assert v.closing_inr == 10 * 10 * 80


def test_peak_follows_the_units_held_each_day():
    v = _value([_t("2024-01-01", "BUY", 10), _t("2025-02-01", "SELL", 6), _t("2025-08-01", "VEST", 3)],
               closes=_days(10.0, d2025_01_15=11.0, d2025_05_05=20.0))
    assert (v.peak_inr, v.peak_on) == (10 * 11 * 80, D("2025-01-15"))     # 110 beats 4 x 20 = 80
    assert v.closing_inr == 7 * 10 * 80


def test_shares_vested_and_sold_the_same_day_count_towards_the_peak():
    v = _value([_t("2025-09-15", "VEST", 5), _t("2025-09-15", "SELL", 5)])
    assert (v.peak_inr, v.closing_inr) == (5 * 10 * 80, 0)


def test_activity_outside_the_year_does_not_count():
    v = _value([_t("2024-01-01", "BUY", 10), _t("2024-06-01", "SELL", 8), _t("2026-01-05", "BUY", 50)])
    assert (v.peak_inr, v.closing_inr) == (2 * 10 * 80, 2 * 10 * 80)


def test_weekends_use_the_last_price_and_rate():
    closes, rates = _days(10.0), _days(80.0)
    for day in ("2025-12-31", "2025-12-30"):
        del closes[D(day)], rates[D(day)]
    closes[D("2025-12-29")], rates[D("2025-12-29")] = 11.0, 81.0
    assert _value([_t("2024-01-01", "BUY", 1)], closes, rates).closing_inr == 11 * 81


def test_dividends_use_the_units_held_before_each_ex_date():
    v = _value([_t("2024-01-01", "BUY", 10), _t("2025-06-10", "BUY", 5)],
               dividends={D("2025-03-10"): 1.0, D("2025-06-10"): 2.0, D("2024-12-24"): 9.0})
    assert v.dividends_inr == (10 * 1 + 10 * 2) * 80


def test_a_split_since_the_year_began_is_refused():
    with pytest.raises(ValueError, match="split"):
        _value([_t("2024-01-01", "BUY", 1)], splits=[D("2026-03-01")])
    _value([_t("2024-01-01", "BUY", 1)], splits=[D("2024-06-01")])


def test_stale_or_missing_data_is_refused_not_guessed():
    early = {d: v for d, v in _days(80.0).items() if d < D("2025-11-01")}
    with pytest.raises(ValueError, match="exchange rate"):
        _value([_t("2024-01-01", "BUY", 1)], rates=early)
    with pytest.raises(ValueError, match="price"):
        _value([_t("2024-01-01", "BUY", 1)], closes=early)


def test_gaps_before_the_shares_were_bought_do_not_matter():
    late = {d: v for d, v in _days(10.0).items() if d > D("2025-06-01")}
    assert _value([_t("2025-07-01", "BUY", 1)], closes=late).closing_inr == 800


def test_sbi_rates_skip_blank_and_misread_days():
    csv = "DATE,PDF FILE,TT BUY,TT SELL\n" + "".join(
        f"2025-01-{i:02d} 09:00,x,{r},0\n" for i, r in enumerate([85.1, 85.2, 0.0, 85.3, 8.53, 853.0, "", 85.4], 1))
    assert parse_sbi_rates(csv) == {
        D("2025-01-01"): 85.1, D("2025-01-02"): 85.2, D("2025-01-04"): 85.3, D("2025-01-08"): 85.4}
    with pytest.raises(ValueError, match="exchange rate"):
        parse_sbi_rates("<html>moved</html>")
