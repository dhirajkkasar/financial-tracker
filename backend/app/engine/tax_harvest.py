"""Tax harvesting: which open lots can be sold this year to save tax. Pure functions.

Indian shares and fund units leave a demat account or folio first-in first-out, so a lot can
only be sold together with every older lot. US brokers let the seller pick the lot.
"""
from __future__ import annotations

import math
from calendar import monthrange
from datetime import date
from typing import Callable

from app.engine.capital_gains import bucket_for

PICKS_LOTS = {"STOCK_US", "RSU"}
NOT_SALEABLE = {"NPS"}              # units are locked in, not sold
WHOLE_UNITS = {"STOCK_IN", "SGB"}
_MIN_AMOUNT_INR = 1.0


def _held_over(buy_date: date, months: int, today: date) -> bool:
    """Strictly more than `months` months, as the Act words it: the anniversary is too early."""
    y, m = divmod(buy_date.month - 1 + months, 12)
    year, month = buy_date.year + y, m + 1
    return today > date(year, month, min(buy_date.day, monthrange(year, month)[1]))


def _by_asset(lots: list[dict]) -> list[list[dict]]:
    grouped: dict[int, list[dict]] = {}
    for lot in lots:
        if lot.get("unrealised_gain") is not None and lot["asset_type"] not in NOT_SALEABLE:
            grouped.setdefault(lot["asset_id"], []).append(lot)
    return [sorted(g, key=lambda l: str(l["buy_date"])) for g in grouped.values()]


def _row(lot: dict, units: float, sale_value: float) -> dict:
    return {
        "asset_id": lot["asset_id"], "asset_name": lot["asset_name"], "asset_type": lot["asset_type"],
        "asset_class": lot["asset_class"], "units_to_sell": round(units, 3), "sale_value": round(sale_value, 2),
    }


def profit_opportunities(
    lots: list[dict], exemption_left: float, tax_on: Callable[[float], float], today: date,
) -> list[dict]:
    """Per asset, the units to sell now for a gain that fits in what is left of the exemption.

    Each row is an alternative: together they may exceed the exemption.
    """
    rows = []
    for asset_lots in _by_asset(lots):
        units = value = gain = 0.0
        for lot in asset_lots:
            if not lot["ltcg_exempt_eligible"] or not _held_over(_as_date(lot["buy_date"]), 12, today):
                break                       # selling further would book a taxable gain
            take, per_unit = lot["units"], lot["unrealised_gain"] / lot["units"]
            if gain + lot["unrealised_gain"] > exemption_left:
                take = (exemption_left - gain) / per_unit
                step = 1 if lot["asset_type"] in WHOLE_UNITS else 1000
                # Round the running total down: a unit too many is a taxed unit.
                take = max(0.0, math.floor((units + take) * step + 1e-6) / step - units)
            units += take
            gain += take * per_unit
            value += take * lot["current_value"] / lot["units"]
            if take < lot["units"]:
                break
        if gain >= _MIN_AMOUNT_INR:
            rows.append({**_row(asset_lots[0], units, value), "gain": round(gain, 2),
                         "tax_saved": round(tax_on(gain), 2)})
    return sorted(rows, key=lambda r: r["gain"], reverse=True)


def loss_opportunities(lots: list[dict], tax_saved_by: Callable[[dict], float]) -> list[dict]:
    """Per asset, the sale that books the largest loss, and the tax it saves this year.

    `tax_saved_by` takes the losses per rate bucket (a negative loss is a gain).
    """
    rows = []
    for asset_lots in _by_asset(lots):
        if asset_lots[0]["asset_type"] in PICKS_LOTS:
            chosen = [l for l in asset_lots if l["unrealised_gain"] < 0]
        else:
            chosen, running, lowest = [], 0.0, 0.0
            for n, lot in enumerate(asset_lots, start=1):
                running += lot["unrealised_gain"]
                if running < lowest:
                    lowest, chosen = running, asset_lots[:n]
        loss = -sum(l["unrealised_gain"] for l in chosen)
        if loss < _MIN_AMOUNT_INR:
            continue
        st = -sum(l["unrealised_gain"] for l in chosen if l["is_short_term"])
        rows.append({
            **_row(chosen[0], sum(l["units"] for l in chosen), sum(l["current_value"] for l in chosen)),
            "unrealised_loss": round(loss, 2), "st_loss": round(st, 2), "lt_loss": round(loss - st, 2),
            "tax_saved": round(tax_saved_by(losses_by_bucket(chosen)), 2),
            "buckets": losses_by_bucket(chosen),
        })
    return sorted(rows, key=lambda r: (r["tax_saved"], r["unrealised_loss"]), reverse=True)


def losses_by_bucket(lots: list[dict]) -> dict[str, float]:
    out: dict[str, float] = {}
    for lot in lots:
        short = lot["is_short_term"]
        bucket = bucket_for(short, lot["stcg_slab"] if short else lot["ltcg_slab"], lot["ltcg_exempt_eligible"])
        out[bucket] = out.get(bucket, 0.0) - lot["unrealised_gain"]
    return out


def _as_date(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)
