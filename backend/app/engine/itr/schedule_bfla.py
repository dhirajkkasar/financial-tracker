"""Schedule BFLA (income after set-off of brought-forward losses) — pure builder.

Complements :mod:`app.engine.itr.schedule_cfl`. Where CFL says how much loss was
brought forward, BFLA says where it landed: per head, the income after current
year losses (CYLA), the brought-forward loss set off against it, and what is left.

Only the capital-gains heads the app can produce are populated (STCG @ 20 % /
app-rate, LTCG @ 12.5 %) can absorb a loss; salary and other sources pass through
unchanged, and the house-property and DTAARate heads stay zero.
The CFL↔BFLA validation tie (CBDT rules 234/235) compares
``ScheduleCFL.AdjTotBFLossInBFLA`` with ``ScheduleBFLA.TotalBFLossSetOff``.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def _r(x: float) -> int:
    return int(Decimal(str(x or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _head(cyl: float, final: float) -> dict:
    """One capital-gains head's ``IncBFLA`` (post-CYLA, b/f set-off, remaining)."""
    bf = max(0.0, cyl - final)
    return {
        "IncOfCurYrUndHeadFromCYLA": _r(max(0.0, cyl)),
        "BFlossPrevYrUndSameHeadSetoff": _r(bf),
        "IncOfCurYrAfterSetOffBFLosses": _r(max(0.0, final)),
    }


def _zero_inc_bfla() -> dict:
    return {
        "IncOfCurYrUndHeadFromCYLA": 0,
        "BFlossPrevYrUndSameHeadSetoff": 0,
        "IncOfCurYrAfterSetOffBFLosses": 0,
    }


def build_schedule_bfla(
    *,
    cyl: dict,
    final: dict,
    setoff: dict,
    gross_total_income: float,
    salary: float = 0.0,
    other_sources: float = 0.0,
) -> dict:
    """Return a complete, schema-valid ``ScheduleBFLA`` node.

    ``cyl``  — income per head after *current-year* losses (before b/f).
    ``final``— income per head after current-year **and** brought-forward set-off.
    """
    cyl_ltcg = cyl.get("ltcg_112a", 0.0) + cyl.get("ltcg_other_12_5", 0.0)
    final_ltcg = final.get("ltcg_112a", 0.0) + final.get("ltcg_other_12_5", 0.0)
    total_bf = _r(setoff.get("cf_stcl_used", 0.0)) + _r(setoff.get("cf_ltcl_used", 0.0))

    return {
        "Salary": {"IncBFLA": {
            "IncOfCurYrUndHeadFromCYLA": _r(salary),
            "IncOfCurYrAfterSetOffBFLosses": _r(salary),
        }},
        "OthSrcExclRaceHorse": {"IncBFLA": {
            "IncOfCurYrUndHeadFromCYLA": _r(other_sources),
            "IncOfCurYrAfterSetOffBFLosses": _r(other_sources),
        }},
        "STCG20Per": {"IncBFLA": _head(cyl.get("stcg_111a", 0.0), final.get("stcg_111a", 0.0))},
        "STCG30Per": {"IncBFLA": _zero_inc_bfla()},
        "STCGAppRate": {"IncBFLA": _head(cyl.get("stcg_slab", 0.0), final.get("stcg_slab", 0.0))},
        "STCGDTAARate": {"IncBFLA": _zero_inc_bfla()},
        "LTCG12_5Per": {"IncBFLA": _head(cyl_ltcg, final_ltcg)},
        "LTCGDTAARate": {"IncBFLA": _zero_inc_bfla()},
        "TotalBFLossSetOff": {"TotBFLossSetoff": total_bf},
        "IncomeOfCurrYrAftCYLABFLA": _r(max(0.0, gross_total_income)),
    }
