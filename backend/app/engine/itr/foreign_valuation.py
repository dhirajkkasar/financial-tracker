"""Schedule FA peak and closing values — pure, no network.

The peak is the highest *rupee* value on any day of the calendar year: that day's
units x that day's closing price x that day's SBI TT buying rate. The closing value
uses the last price and rate of the year. Nothing is guessed: a hole in the prices
or rates is an error, not an estimate.
"""
from __future__ import annotations

import csv
import io
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

from app.engine.itr.schedule_fa import calendar_year_window
from app.engine.lot_helper import LotHelper

# Longest run without a trading day or an SBI rate sheet that is still ordinary.
_MAX_GAP = timedelta(days=10)
# A rate this far from the typical one around it is a misread PDF, not a market move.
_MISREAD = 0.15
_EPS = 1e-6


@dataclass(frozen=True)
class MarketHistory:
    """Daily USD closes for one share, as traded (split-adjusted to today)."""

    closes: dict[date, float]
    dividends: dict[date, float] = field(default_factory=dict)    # ex-date -> USD per share
    splits: list[date] = field(default_factory=list)
    name: str = ""
    address: str = ""
    zip_code: str = ""
    is_fund: bool = False


@dataclass(frozen=True)
class HoldingValue:
    peak_inr: float
    peak_on: date | None
    closing_inr: float
    dividends_inr: float


class _Series:
    """Latest value on or before a day."""

    def __init__(self, values: dict[date, float], what: str):
        self._days, self._values, self._what = sorted(values), values, what

    def on(self, day: date) -> float:
        i = bisect_right(self._days, day)
        if not i or day - self._days[i - 1] > _MAX_GAP:
            raise ValueError(f"No {self._what} is available for {day.isoformat()}")
        return self._values[self._days[i - 1]]


def value_holding(
    txns, fy_label: str, market: MarketHistory, usd_rates: dict[date, float]
) -> HoldingValue:
    start, end = calendar_year_window(fy_label)
    if any(day >= start for day in market.splits):
        raise ValueError(
            "The share has split since the year began, so past prices no longer match the units held"
        )
    lots, sells = LotHelper(stcg_days=730).build_lots_sells([t for t in txns if t.date <= end])
    bought: dict[date, float] = {}
    sold: dict[date, float] = {}
    for lot in lots:
        bought[lot.buy_date] = bought.get(lot.buy_date, 0.0) + lot.units
    for sell in sells:
        sold[sell.date] = sold.get(sell.date, 0.0) + sell.units

    price = _Series(market.closes, "share price")
    rate = _Series(usd_rates, "SBI exchange rate")
    units = sum(u for d, u in bought.items() if d < start) - sum(u for d, u in sold.items() if d < start)
    peak, peak_on, dividends = 0.0, None, 0.0
    day = start
    while day <= end:
        if day in market.dividends and units > _EPS:
            # Shares bought on the ex-date do not earn that dividend.
            dividends += units * market.dividends[day] * rate.on(day)
        held = units + bought.get(day, 0.0)      # before the day's sales
        if held > _EPS:
            value = held * price.on(day) * rate.on(day)
            if value > peak:
                peak, peak_on = value, day
        units = held - sold.get(day, 0.0)
        day += timedelta(days=1)
    closing = units * price.on(end) * rate.on(end) if units > _EPS else 0.0
    return HoldingValue(peak, peak_on, closing, dividends)


def parse_sbi_rates(text: str) -> dict[date, float]:
    """``{day: TT buying rate}`` from a CSV with DATE and TT BUY columns."""
    rows: list[tuple[date, float]] = []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            rows.append((date.fromisoformat((row.get("DATE") or "")[:10]), float(row.get("TT BUY") or 0)))
        except ValueError:
            continue
    rows = sorted(r for r in rows if r[1] > 0)
    out = {}
    for i, (day, value) in enumerate(rows):
        typical = median(v for _, v in rows[max(0, i - 10): i + 11])
        if abs(value - typical) <= _MISREAD * typical:
            out[day] = value
    if not out:
        raise ValueError("Could not read the SBI exchange rates")
    return out
