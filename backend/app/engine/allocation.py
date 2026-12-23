"""
Allocation engine — pure functions, no DB access.

compute_allocation: groups asset current values by asset_class, returns % breakdown.
find_top_gainers: sorts assets by absolute_return_pct, returns top N gainers/losers.
"""
from collections import defaultdict
from typing import Optional

# Property cannot be bought or sold in small steps, so targets leave it out.
TARGET_CLASSES = ("EQUITY", "DEBT", "GOLD")


def compute_allocation(entries: list[dict]) -> dict:
    """
    Group current values by asset_class and compute percentage of total.

    Args:
        entries: list of {"asset_class": str, "current_value": float}

    Returns:
        {
          "total_value": float,
          "allocations": [{"asset_class": str, "value_inr": float, "pct_of_total": float}, ...]
          # sorted by value_inr desc, zero-value classes excluded
        }
    """
    grouped: dict[str, float] = defaultdict(float)
    for entry in entries:
        grouped[entry["asset_class"]] += entry["current_value"]

    total = sum(grouped.values())

    if total <= 0:
        return {"total_value": 0.0, "allocations": []}

    allocations = [
        {
            "asset_class": cls,
            "value_inr": value,
            "pct_of_total": round(value / total * 100, 4),
        }
        for cls, value in grouped.items()
        if value > 0
    ]
    allocations.sort(key=lambda x: x["value_inr"], reverse=True)

    return {"total_value": total, "allocations": allocations}


def find_top_gainers(
    entries: list[dict],
    n: int = 5,
    gainers: bool = True,
) -> list[dict]:
    """
    Return the top N assets sorted by absolute_return_pct.

    Args:
        entries: list of dicts that include "absolute_return_pct" (float | None)
        n:       how many to return
        gainers: True → sort descending (best gains first)
                 False → sort ascending (worst losses first)

    Returns:
        Filtered and sorted list of up to n entries.
    """
    valid = [e for e in entries if e.get("absolute_return_pct") is not None]
    valid.sort(key=lambda e: e["absolute_return_pct"], reverse=gainers)
    return valid[:n]


def check_targets(targets: dict[str, int], band: int) -> Optional[str]:
    """What is wrong with a set of targets, or None. A class may be left without one."""
    unknown = [c for c in targets if c not in TARGET_CLASSES]
    if unknown:
        return f"{unknown[0]} cannot have a target; only {', '.join(TARGET_CLASSES)} can."
    if any(not 0 <= t <= 100 for t in targets.values()):
        return "Each target must be between 0 and 100."
    if not 1 <= band <= 20:
        return "Choose a range from 1 to 20 points."
    total = sum(targets.values())
    if len(targets) == len(TARGET_CLASSES) and total != 100:
        return f"The targets add up to {total}%. They need to add up to 100%."
    if total > 100:
        return f"The targets add up to {total}%. They cannot go over 100%."
    return None


def compare_with_targets(values: dict[str, float], targets: dict[str, int], band: int) -> list[dict]:
    """Each class's share against its target, and the money that would bring it back.

    ``move_inr`` moved between classes, or ``new_money_inr`` added: to the class itself when it is
    below its target, to the others when it is above.
    """
    total = sum(values.values())
    if total <= 0:
        return []
    rows = []
    for cls in dict.fromkeys([*TARGET_CLASSES, *values]):
        value, target = values.get(cls, 0.0), targets.get(cls)
        if not value and target is None:
            continue
        row = {"asset_class": cls, "value_inr": value, "pct": round(value / total * 100, 2), "target_pct": target,
               "drift_pts": None, "outside_range": False, "move_inr": None, "new_money_inr": None}
        if target is not None:
            share = target / 100
            drift = value / total * 100 - target
            move = share * total - value
            if move > 0:
                new_money = move / (1 - share) if share < 1 else None
            else:
                new_money = value / share - total if share else None
            row.update(drift_pts=round(drift, 2), outside_range=abs(drift) > band, move_inr=round(move, 2),
                       new_money_inr=None if new_money is None else round(new_money, 2))
        rows.append(row)
    return rows
