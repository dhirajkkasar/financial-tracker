"""Figures a return takes from transactions: dividend dates, and holdings at cost."""
from __future__ import annotations

from datetime import date

from app.engine.lot_helper import LotHelper

# The form's advance-tax periods: cell name -> last (month, day).
PERIODS = {
    "Upto15Of6": (6, 15), "Upto15Of9": (9, 15), "Up16Of9To15Of12": (12, 15),
    "Up16Of12To15Of3": (3, 15), "Up16Of3To31Of3": (3, 31),
}


def dividend_period(day: date, fy_start_year: int) -> str:
    for cell, (month, last) in PERIODS.items():
        if day <= date(fy_start_year + (month < 4), month, last):
            return cell
    raise ValueError(f"{day} is outside the financial year")


def split_dividends(total: int, typed: dict, portfolio: dict) -> dict[str, int]:
    """``total`` by period, or ``{}`` when the dates are not known."""
    def whole(source: dict) -> dict[str, int]:
        return {cell: round(source.get(cell, 0)) for cell in PERIODS}

    if any(typed.values()):
        out = whole(typed)
        return out if sum(out.values()) == total else {}
    out = whole(portfolio)
    gap = total - sum(out.values())
    # Rounding and small valuation gaps go to the largest period; more than that is unknown.
    if not any(out.values()) or abs(gap) > max(10, total * 0.01):
        return {}
    largest = max(out, key=out.get)
    out[largest] += gap
    return out


def split_gains(dated: list[tuple[date, float]], left: int, fy_start_year: int) -> dict[str, int]:
    """What is ``left`` of a class of gains after losses, by the period of the sale.

    Losses take the earliest gains first. A gain without a date counts in the first
    period, so that interest for late advance tax is never understated.
    """
    out = dict.fromkeys(PERIODS, 0.0)
    for day, gain in dated:
        out[dividend_period(day, fy_start_year)] += gain
    out = {cell: max(0, round(gain)) for cell, gain in out.items()}
    gap = left - sum(out.values())
    if 0 < gap <= max(2, len(dated)):
        out[max(out, key=out.get)] += gap
    elif gap > 0:
        out["Upto15Of6"] += gap
    for cell in PERIODS:
        taken = min(out[cell], max(0, -gap))
        out[cell] -= taken
        gap += taken
    return out


def cost_held(txns) -> float:
    """Cost of the lots still held after ``txns``."""
    helper = LotHelper(stcg_days=365)
    lots, sells = helper.build_lots_sells(txns)
    sold: dict[str, float] = {}
    for m in helper.match(lots, sells):
        sold[m["lot_id"]] = sold.get(m["lot_id"], 0.0) + m["units_sold"]
    return sum(
        lot.buy_amount_inr * max(0.0, lot.units - sold.get(lot.lot_id, 0.0)) / lot.units for lot in lots
    )


def instalments_paid(start: date, end: date) -> int:
    """Monthly instalments from ``start`` up to and including ``end``."""
    return (end.year - start.year) * 12 + end.month - start.month + (end.day >= start.day)
