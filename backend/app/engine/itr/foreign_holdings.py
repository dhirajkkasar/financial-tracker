"""Detect foreign shares that Schedule FA must disclose — pure, no DB.

Schedule FA covers anything held **at any time** in the calendar year ending
inside the FY, whether or not it was sold. Gains cannot reveal that (an unsold
holding has none), so this works from the transactions themselves.
"""
from __future__ import annotations

from typing import Optional

from app.engine.itr.schedule_fa import calendar_year_window
from app.engine.lot_engine import match_lots
from app.engine.lot_helper import LotHelper

FOREIGN_ASSET_TYPES = frozenset({"STOCK_US", "RSU"})
_EPS = 1e-6


def detect_foreign_holding(
    asset_id: int, name: str, identifier: Optional[str], txns, fy_label: str
) -> Optional[dict]:
    """What the portfolio knows about one holding in the window, or ``None``.

    Peak and closing *values* need market prices and exchange rates the portfolio
    does not keep, so they are left for the taxpayer to supply.
    """
    start, end = calendar_year_window(fy_label)
    lots, sells = LotHelper(stcg_days=730).build_lots_sells(
        [t for t in txns if t.date <= end]
    )
    before = {}
    for m in match_lots(lots, [s for s in sells if s.date < start]):
        before[m["lot_id"]] = before.get(m["lot_id"], 0.0) + m["units_sold"]

    # (lot, units held at the window's start or acquired inside it)
    held = [(lot, lot.units - before.get(lot.lot_id, 0.0)) for lot in lots]
    held = [(lot, units) for lot, units in held if units > _EPS]
    window_sells = [s for s in sells if s.date >= start]
    if not held and not window_sells:
        return None

    total = sum(units for _, units in held)
    return {
        "asset_id": asset_id,
        "name": name,
        "identifier": identifier or "",
        "units_opening": sum(u for lot, u in held if lot.buy_date < start),
        "units_closing": max(0.0, total - sum(s.units for s in window_sells)),
        "first_acquired": min((lot.buy_date for lot, _ in held), default=start).isoformat(),
        "initial_inr": sum(u * lot.buy_price_per_unit for lot, u in held),
        "gross_proceeds_inr": sum(s.amount_inr for s in window_sells),
    }
