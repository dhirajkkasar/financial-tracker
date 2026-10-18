"""Schedule CFL (carry-forward of losses) — pure builder.

Turns the app's unabsorbed STCL/LTCL rows into the ITR-2 ``ScheduleCFL`` node:

* one ``LossCFFromPrev*YearFromAY`` block per loss year (blocks 1-4 carry the
  detailed ``CarryFwdLossDetail`` shape, 5-8 the ``CarryFwdWithoutLossDetail``
  shape — both require ``DateOfFiling``);
* the summary nodes ``TotalOfBFLossesEarlierYrs`` (the opening pool),
  ``AdjTotBFLossInBFLA`` (the part set off this year) and ``CurrentAYloss``
  (the current year's fresh loss), and ``TotalLossCFSummary`` (what remains).

Block index = ``current_ay_year - loss_ay_year`` (1 = the year just ended,
8 = eight years ago). Anything outside 1..8 has expired and is dropped.

Amounts are whole rupees (the utility's convention).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

# Block index (current AY year - loss AY year) -> schema property name.
_BLOCK_KEYS = {
    1: "LossCFFromPrevYrToAY",
    2: "LossCFFromPrev2ndYearFromAY",
    3: "LossCFFromPrev3rdYearFromAY",
    4: "LossCFFromPrev4thYearFromAY",
    5: "LossCFFromPrev5thYearFromAY",
    6: "LossCFFromPrev6thYearFromAY",
    7: "LossCFFromPrev7thYearFromAY",
    8: "LossCFFromPrev8thYearFromAY",
}

# Statutory carry-forward window (s.72/73/74): eight assessment years.
MAX_CARRY_YEARS = 8


@dataclass(frozen=True)
class BroughtForwardLoss:
    """One unabsorbed loss from a prior assessment year."""

    loss_type: str          # "STCL" | "LTCL"
    ay_label: str           # the AY the loss arose in, e.g. "2025-26"
    amount: float           # originally arising
    remaining: float        # still unabsorbed
    filing_date: str = ""   # YYYY-MM-DD the loss return was filed


def _r(x: float) -> int:
    return int(Decimal(str(x or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _ay_year(ay_label: str) -> int:
    return int(str(ay_label).split("-")[0])


def _due_date(ay_label: str) -> str:
    """Fallback DateOfFiling when a legacy row has none: the AY's due date."""
    return f"{_ay_year(ay_label) + 1}-07-31"


def _summary(stcg: float, ltcl: float) -> dict:
    return {
        "TotalHPPTILossCF": 0,
        "TotalSTCGPTILossCF": _r(max(0.0, stcg)),
        "TotalLTCGPTILossCF": _r(max(0.0, ltcl)),
        "OthSrcLossRaceHorseCF": 0,
    }


def build_schedule_cfl(
    *,
    current_ay: str,
    brought_forward: list[BroughtForwardLoss],
    setoff_stcl: float,
    setoff_ltcl: float,
    created_stcl: float,
    created_ltcl: float,
) -> dict:
    """Return a ``ScheduleCFL`` node ready to overlay onto the skeleton."""
    current_year = _ay_year(current_ay)
    blocks: dict[str, dict] = {}
    pool_stcl = 0.0
    pool_ltcl = 0.0

    for bf in brought_forward:
        amount = max(0.0, bf.remaining)
        if amount == 0:
            continue
        index = current_year - _ay_year(bf.ay_label)
        if index < 1 or index > MAX_CARRY_YEARS:
            continue  # expired, or not yet a prior year — never reportable
        node = blocks.setdefault(
            _BLOCK_KEYS[index],
            {"stcg": 0.0, "ltcl": 0.0,
             "date": bf.filing_date or _due_date(bf.ay_label)},
        )
        if bf.loss_type == "STCL":
            node["stcg"] += amount
            pool_stcl += amount
        elif bf.loss_type == "LTCL":
            node["ltcl"] += amount
            pool_ltcl += amount
        else:
            raise ValueError(f"Unknown loss type {bf.loss_type!r}")

    out: dict = {}
    for key, node in blocks.items():
        out[key] = {"CarryFwdLossDetail": {
            "DateOfFiling": node["date"],
            "TotalHPPTILossCF": 0,
            "TotalSTCGPTILossCF": _r(node["stcg"]),
            "TotalLTCGPTILossCF": _r(node["ltcl"]),
        }}

    out["TotalOfBFLossesEarlierYrs"] = {"LossSummaryDetail": _summary(pool_stcl, pool_ltcl)}
    out["AdjTotBFLossInBFLA"] = {"LossSummaryDetail": _summary(setoff_stcl, setoff_ltcl)}
    out["CurrentAYloss"] = {"LossSummaryDetail": _summary(created_stcl, created_ltcl)}
    out["TotalLossCFSummary"] = {"LossSummaryDetail": _summary(
        pool_stcl - setoff_stcl + created_stcl,
        pool_ltcl - setoff_ltcl + created_ltcl,
    )}
    return out
