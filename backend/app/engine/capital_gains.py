"""Capital gains by rate bucket: loss set-off, the 112A exemption and the tax that results.

One set of rules for the tax page, the harvesting suggestions and the ITR.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.engine.income_tax import IncomeTaxConfig, compute_slab_tax, compute_surcharge

BUCKETS = ("stcg_111a", "stcg_slab", "ltcg_112a", "ltcg_other_12_5")

STCG_111A_PCT = 20.0
LTCG_PCT = 12.5
LTCG_112A_EXEMPTION_INR = 125_000.0


def whole_rupees(x: float) -> float:
    """Whole rupees, so every schedule built from a figure adds up exactly."""
    return float(Decimal(str(x or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def bucket_for(is_short_term: bool, slab_rated: bool, exempt_eligible: bool) -> str:
    if slab_rated:
        return "stcg_slab"      # a "long-term" gain taxed at slab is deemed short-term (s.50AA)
    if is_short_term:
        return "stcg_111a"
    return "ltcg_112a" if exempt_eligible else "ltcg_other_12_5"


def _absorb(pools: dict, loss: float) -> tuple[dict, float]:
    """(pools after offsetting ``loss`` pro-rata, the unused remainder)."""
    total = sum(pools.values())
    used = min(loss, total)
    out, left = {}, used
    keys = [k for k, v in pools.items() if v > 0]
    for i, key in enumerate(keys):
        take = left if i == len(keys) - 1 else min(left, whole_rupees(pools[key] * used / total))
        out[key] = pools[key] - take
        left -= take
    return {k: out.get(k, 0.0) for k in pools}, loss - used


def apply_setoff(gains: dict, losses: dict, cf_stcl: float, cf_ltcl: float):
    """Set losses off in the order the ITR does.

    1. Within a rate class (20% STCG, slab STCG, 12.5% LTCG).
    2. A class's net STCL against the other STCG class, then LTCG.
    3. Brought forward: STCL against STCG; LTCL against LTCG, its only use; then
       any STCL left against LTCG.
    """
    net = {b: gains[b] - losses[b] for b in BUCKETS}
    ltcg_net = {k: net[k] for k in ("ltcg_112a", "ltcg_other_12_5")}
    ltcg, ltcl_left = _absorb(
        {k: max(0.0, v) for k, v in ltcg_net.items()},
        sum(max(0.0, -v) for v in ltcg_net.values()),
    )
    stcg = {k: max(0.0, net[k]) for k in ("stcg_111a", "stcg_slab")}
    class_income = {**stcg, "ltcg": sum(ltcg.values())}

    cross: dict[str, dict] = {}
    stcl_left = 0.0
    for source, other in (("stcg_111a", "stcg_slab"), ("stcg_slab", "stcg_111a")):
        loss = max(0.0, -net[source])
        after_stcg, rest = _absorb({other: stcg[other]}, loss)
        ltcg, unused = _absorb(ltcg, rest)
        stcg.update(after_stcg)
        cross[source] = {"loss": loss, "stcg": loss - rest, "ltcg": rest - unused,
                         "left": unused}
        stcl_left += unused

    stcg_loss = losses["stcg_111a"] + losses["stcg_slab"]
    stcl_on_ltcg = sum(c["ltcg"] for c in cross.values())
    ltcg_loss = losses["ltcg_112a"] + losses["ltcg_other_12_5"]
    cyl = {**stcg, **ltcg}

    stcg, stcl_rest = _absorb(stcg, cf_stcl)
    ltcg, ltcl_rest = _absorb(ltcg, cf_ltcl)
    ltcg, stcl_unused = _absorb(ltcg, stcl_rest)

    applied = {
        "stcl_on_stcg": stcg_loss - stcl_on_ltcg - stcl_left,
        "stcl_on_ltcg": stcl_on_ltcg,
        "ltcl_on_ltcg": ltcg_loss - ltcl_left,
        "cf_stcl_used": cf_stcl - stcl_unused,
        "cf_stcl_left": stcl_unused,
        "cf_ltcl_used": cf_ltcl - ltcl_rest,
        "cf_ltcl_left": ltcl_rest,
        # Schedule CG's set-off table works on class-net figures.
        "class_income": class_income,
        "cross": cross,
    }
    return stcg, ltcg, applied, {"stcl": stcl_left, "ltcl": ltcl_left}, cyl, net


@dataclass(frozen=True)
class CapitalGainsTax:
    net: dict[str, float]       # per bucket, after set-off, before the exemption
    tax: dict[str, float]       # per bucket, before surcharge and cess
    tax_with_levies: dict[str, float]       # per bucket, with its share of both
    taxable: dict[str, float]   # per bucket, what is charged: after both exemptions
    exemption_used: float
    surcharge: float
    cess: float
    total: float


def compute_tax(
    gains: dict, losses: dict, total_income: float, config: IncomeTaxConfig,
    cf_stcl: float = 0.0, cf_ltcl: float = 0.0, basic_exemption: float = 0.0,
) -> CapitalGainsTax:
    """Tax on a year's capital gains after losses. Losses come off before the exemption.

    ``basic_exemption`` is the tax-free slab. The part that other income (``total_income`` includes the
    gains) leaves unused comes off the gains with a rate of their own, highest rate first, as in the ITR.
    """
    stcg, ltcg, *_ = apply_setoff(gains, losses, cf_stcl, cf_ltcl)
    net = {**stcg, **ltcg}
    exemption = min(net["ltcg_112a"], LTCG_112A_EXEMPTION_INR)
    _, slab_pct = compute_slab_tax(total_income, config)
    spare = max(0.0, basic_exemption - max(0.0, total_income - (sum(net.values()) - net["stcg_slab"])))
    taxable = {**net, "ltcg_112a": net["ltcg_112a"] - exemption}
    for b in ("stcg_111a", "ltcg_other_12_5", "ltcg_112a"):
        used = min(spare, taxable[b])
        taxable[b] -= used
        spare -= used
    rates = {"stcg_111a": STCG_111A_PCT, "stcg_slab": slab_pct, "ltcg_112a": LTCG_PCT, "ltcg_other_12_5": LTCG_PCT}
    tax = {b: taxable[b] * rates[b] / 100 for b in BUCKETS}
    # The 15% surcharge cap covers gains taxed at special rates, not those taxed at slab.
    special = sum(tax.values()) - tax["stcg_slab"]
    special_surcharge = compute_surcharge(special, total_income, config, is_capital_gains=True)
    slab_surcharge = compute_surcharge(tax["stcg_slab"], total_income, config)
    surcharge = special_surcharge + slab_surcharge
    with_levies = {
        b: (t + (slab_surcharge if b == "stcg_slab" else special_surcharge * t / special if special else 0.0))
        * (1 + config.cess_pct / 100)
        for b, t in tax.items()
    }
    cess = (sum(tax.values()) + surcharge) * config.cess_pct / 100
    return CapitalGainsTax(net, tax, with_levies, taxable, exemption, surcharge, cess, sum(tax.values()) + surcharge + cess)
