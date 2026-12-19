"""What the portfolio knows that a return needs beyond realised gains."""
from __future__ import annotations

from datetime import date

from app.engine.itr.portfolio_facts import cost_held, dividend_period, instalments_paid
from app.repositories.unit_of_work import UnitOfWork

_SHARES = {"STOCK_IN", "STOCK_US", "RSU", "MF", "SGB"}
_INDIAN_DIVIDENDS = {"STOCK_IN", "MF"}
_SALES = {"SELL", "REDEMPTION", "SWITCH_OUT"}


def portfolio_facts(uow: UnitOfWork, member_id: int, fy_label: str) -> dict:
    """``dividends`` by period, ``vests``, ``assets`` at cost on 31 March, and assets ``sold``."""
    year = int(fy_label[:4])
    start, end = date(year, 4, 1), date(year + 1, 3, 31)
    dividends: dict[str, float] = {}
    vests, vested = 0.0, False
    held = {"deposits": 0.0, "shares": 0.0, "jewellery": 0.0}
    immovable, sold = [], []
    for a in uow.assets.list(active=None, member_ids=[member_id]):
        kind = a.asset_type.value
        txns = [t for t in uow.transactions.list_by_asset(a.id) if t.date <= end]
        this_year = [t for t in txns if t.date >= start]
        for t in this_year:
            if t.type.value == "DIVIDEND" and kind in _INDIAN_DIVIDENDS:
                cell = dividend_period(t.date, year)
                dividends[cell] = dividends.get(cell, 0.0) + t.amount_inr / 100
            elif t.type.value == "VEST":
                vested = True
                vests += (t.units or 0) * (t.price_per_unit or 0) * (t.forex_rate or 0)
        if any(t.type.value in _SALES for t in this_year):
            sold.append(a.name)

        if kind in _SHARES:
            held["shares"] += cost_held(txns)
        elif kind == "GOLD":
            held["jewellery"] += cost_held(txns)
        elif kind == "REAL_ESTATE":
            cost = sum(-t.amount_inr for t in txns if t.amount_inr < 0) / 100
            if cost and not any(t.type.value in _SALES for t in txns):
                immovable.append({"description": a.name[:25], "amount": round(cost)})
        elif kind in {"FD", "RD"}:
            fd = uow.fd.get_by_asset_id(a.id)
            if fd and fd.start_date <= end < fd.maturity_date and not any(
                t.type.value in {"WITHDRAWAL", "REDEMPTION"} for t in txns
            ):
                count = instalments_paid(fd.start_date, end) if kind == "RD" else 1
                held["deposits"] += count * fd.principal_amount / 100
    return {
        "dividends": dividends,
        "vests": vests,
        "vested": vested,
        "assets": {**{k: round(v) for k, v in held.items()}, "immovable": immovable},
        "sold": sorted(set(sold)),
    }
