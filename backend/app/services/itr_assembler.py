"""Assemble an ITR draft from portfolio gains + the per-year input document.

Pure: takes the ``ReturnInput`` and the ``TaxService.get_tax_summary`` dict and
returns a serialisable :class:`ReturnDraft`. No DB access — the ``ItrService``
orchestrates persistence.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date

from app.engine.itr.ay import fy_to_ay
from app.engine.itr.form_selector import FormSelectionInput, select_form
from app.engine.itr.schedule_112a import Schedule112ALot, build_schedule_112a
from app.engine.itr.tax_compute import IncomeBuckets, compare_regimes, compute_return_tax
from app.schemas.itr_models import ReturnInput


@dataclass
class ReturnDraft:
    member_id: int
    fy_label: str
    ay_label: str
    form: str
    form_reasons: list[str]
    salary_taxable: float
    buckets: dict          # net of set-off — drives the tax computation
    gross: dict            # current-year gains/losses *before* set-off (CG schedule)
    tax: dict
    schedule_112a: dict
    setoff: dict
    carryforward: dict
    # Income per head *after current-year losses* but before brought-forward
    # set-off — what Schedule BFLA calls the post-CYLA income.
    cyl: dict = field(default_factory=dict)
    # Schedule FA rows (foreign equity/debt holdings), calendar-year values in INR.
    foreign_assets: list = field(default_factory=list)
    # Schedule FSI / TR1 rows (foreign income + the tax credit on it), in INR.
    foreign_income: list = field(default_factory=list)
    # Both regimes' liability for these facts, and which one wins. Computed
    # regardless of the chosen `regime` so the UI can show what the choice costs.
    regime_comparison: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_json_dict(self) -> dict:
        return asdict(self)


# ── Income composition ────────────────────────────────────────────────────────

def taxable_salary(inp: ReturnInput) -> float:
    """Sum the taxable salary across Form 16s (net of 10/16 deductions)."""
    total = 0.0
    for f in inp.salary:
        if f.total_taxable_income:
            total += f.total_taxable_income
        else:
            total += (
                f.gross_salary
                - f.exemptions_10
                - f.standard_deduction
                - f.professional_tax
            )
    return total


def other_interest_total(inp: ReturnInput, summary: dict) -> tuple[float, dict]:
    """Declared savings/other interest + FD/RD interest from the portfolio."""
    oi = inp.other_income
    fd_interest = 0.0
    for a in summary.get("interest", {}).get("assets", []):
        fd_interest += a.get("interest", 0.0)
    term_deposit = (
        oi.term_deposit_interest_override
        if oi.term_deposit_interest_override is not None
        else fd_interest
    )
    total = oi.savings_interest + oi.other_interest + oi.interest_on_it_refund + term_deposit
    return total, {"fd_interest": fd_interest, "term_deposit_used": term_deposit}


def chapter_via_total(inp: ReturnInput) -> float:
    """Total Chapter VI-A deduction claimed across the Form 16s.

    Only the **old** regime can use it — s.115BAC forgoes these deductions — and
    the tax engine clamps it to the income it comes out of. The keys are schema
    section names (``Section80C``, ...); the builders refuse anything else.
    """
    return float(sum(sum((f.chapter_via or {}).values()) for f in inp.salary))


def _gross_gains(summary: dict) -> tuple[dict, dict, float, float]:
    """Split gross gains into rate buckets; also return current-year STCL/LTCL."""
    stcg = {"stcg_111a": 0.0, "stcg_slab": 0.0}
    ltcg = {"ltcg_112a": 0.0, "ltcg_other_12_5": 0.0}
    stcg_loss = 0.0
    ltcg_loss = 0.0

    for a in summary.get("stcg", {}).get("assets", []):
        gain = a.get("gain", 0.0)
        if gain >= 0:
            stcg["stcg_slab" if a.get("is_slab") else "stcg_111a"] += gain
        else:
            stcg_loss += -gain

    for a in summary.get("ltcg", {}).get("assets", []):
        gain = a.get("gain", 0.0)
        if gain >= 0:
            ltcg["ltcg_other_12_5" if not a.get("ltcg_exempt_eligible") else "ltcg_112a"] += gain
        else:
            ltcg_loss += -gain

    return stcg, ltcg, stcg_loss, ltcg_loss


def _brought_forward_rows(cf: dict) -> list[dict]:
    """Flatten the per-type carry-forward summary into per-(type, AY) rows.

    Schedule CFL places each loss under the block for the AY it arose in, so the
    builder needs the originating AY — not just a STCL/LTCL total.
    """
    rows: list[dict] = []
    for loss_type, key in (("STCL", "stcl"), ("LTCL", "ltcl")):
        for r in cf.get(key, []):
            rows.append({
                "loss_type": loss_type,
                "ay_label": fy_to_ay(r["fy_label"]),
                "amount": r.get("amount_inr", r.get("remaining_inr", 0.0)),
                "remaining": r.get("remaining_inr", 0.0),
                "filing_date": r.get("date_of_filing") or "",
            })
    return rows


def _min_relief(row: dict) -> float:
    """The theoretical credit for one country: min(foreign tax, Indian tax)."""
    return min(
        max(0.0, float(row.get("tax_paid_abroad", 0.0) or 0.0)),
        max(0.0, float(row.get("tax_payable_inr", 0.0) or 0.0)),
    )


def _relief_for_row(row: dict) -> float:
    """The credit reported for one country — the allowed figure when set."""
    allowed = row.get("relief_inr")
    return _min_relief(row) if allowed is None else max(0.0, float(allowed))


def _foreign_income_rows(inp: ReturnInput, tax0) -> list[dict]:
    """Build this year's Schedule FSI/TR1 row from the input document.

    The Indian tax attributable to the foreign dividends is taken as their
    pro-rata share of the slab tax on normal income — an explainable, computed
    figure rather than a guess, and the same cap the tax computation applies.
    """
    dividends = float(inp.foreign.dividends or 0.0)
    tax_paid = float(inp.foreign.tax_paid_abroad or 0.0)
    if dividends <= 0 and tax_paid <= 0:
        return []
    normal_income = float(getattr(tax0, "normal_income", 0.0) or 0.0)
    share = (dividends / normal_income) if normal_income else 0.0
    tax_payable = float(getattr(tax0, "normal_tax_inr", 0.0) or 0.0) * share
    return [{
        "country": inp.foreign.country or "UNITED STATES OF AMERICA",
        "tin": inp.foreign.tin or "NA",
        "dividends": dividends,
        "tax_paid_abroad": tax_paid,
        "tax_payable_inr": tax_payable,
        "relief_section": inp.foreign.relief_section,
    }]


def _foreign_asset_rows(
    inp: ReturnInput, summary: dict, fy_label: str, warnings: list[str]
) -> list[dict]:
    """Schedule FA rows from the input's foreign-holding overrides.

    The portfolio knows a foreign asset's *gains* but not its opening/peak/closing
    balances in the reporting (calendar) year, so the user supplies those. We warn
    about any foreign asset that shows activity but has no override, since its FA
    row would otherwise be missing.

    An override may declare its amounts in a foreign currency (``currency``) — they
    are converted at the Rule 115 TT Buy rate for the calendar-year end, or at an
    explicit ``fx_rate`` when one is pinned.
    """
    from app.engine.itr.fx import convert_inr
    from app.engine.itr.schedule_fa import calendar_year_window

    as_of = calendar_year_window(fy_label)[1]
    rows: list[dict] = []
    covered: set[str] = set()
    for ov in inp.foreign.fa_asset_overrides:
        entity = str(ov.get("entity") or ov.get("name") or "").strip()
        currency = str(ov.get("currency") or "INR").upper()
        override_rate = ov.get("fx_rate")

        def _amount(field: str) -> float:
            value = float(ov.get(field) or 0.0)
            if value == 0.0 or currency == "INR":
                return value
            return convert_inr(value, currency, as_of, override=override_rate)

        rows.append({
            "country": str(ov.get("country") or "UNITED STATES OF AMERICA").strip(),
            "entity": entity or "NA",
            "address": str(ov.get("address") or "NA"),
            "zip_code": str(ov.get("zip_code") or ov.get("zip") or "NA"),
            "nature": str(ov.get("nature") or "LISTED FOREIGN COMPANY"),
            "acquire_date": str(ov.get("acquire_date") or ""),
            "initial": _amount("initial"),
            "peak": _amount("peak"),
            "closing": _amount("closing"),
            "gross_paid": _amount("gross_paid"),
            "gross_proceeds": _amount("gross_proceeds"),
        })
        if entity:
            covered.add(entity.lower())

    for key in ("stcg", "ltcg"):
        for a in summary.get(key, {}).get("assets", []):
            if a.get("asset_type") != "STOCK_US":
                continue
            name = str(a.get("asset_name") or "").strip()
            if name.lower() in covered:
                continue
            warnings.append(
                f"Foreign asset {name or '?'} has no Schedule FA details — add a "
                "fa_asset_overrides entry with its country and calendar-year balances"
            )
    return rows


def _absorb(pools: dict, loss: float) -> float:
    """Offset ``loss`` against the pools pro-rata; return the unused remainder."""
    total = sum(max(0.0, v) for v in pools.values())
    used = min(loss, total)
    if total > 0 and used > 0:
        factor = 1.0 - used / total
        for key in pools:
            pools[key] = max(0.0, pools[key]) * factor
    return loss - used


def _apply_setoff(stcg, ltcg, stcg_loss, ltcg_loss, cf_stcl, cf_ltcl):
    """Statutory order: current STCL -> STCG -> LTCG; LTCL -> LTCG; then b/f."""
    applied = {}

    # Current-year STCL: STCG first, then LTCG.
    rem = _absorb(stcg, stcg_loss)
    applied["stcl_on_stcg"] = stcg_loss - rem
    rem = _absorb(ltcg, rem)
    applied["stcl_on_ltcg"] = stcg_loss - applied["stcl_on_stcg"] - rem
    stcl_left = rem

    # Current-year LTCL: LTCG only.
    rem = _absorb(ltcg, ltcg_loss)
    applied["ltcl_on_ltcg"] = ltcg_loss - rem
    ltcl_left = rem

    # Snapshot after current-year set-off, before brought-forward losses: the
    # "income under the head after CYLA" that Schedule BFLA reports.
    cyl = {**stcg, **ltcg}

    # Brought-forward STCL: STCG first, then LTCG.
    rem = _absorb(stcg, cf_stcl)
    cf_stcl_used = cf_stcl - rem
    rem2 = _absorb(ltcg, rem)
    applied["cf_stcl_used"] = cf_stcl_used + (rem - rem2)
    applied["cf_stcl_left"] = rem2

    # Brought-forward LTCL: LTCG only.
    rem = _absorb(ltcg, cf_ltcl)
    applied["cf_ltcl_used"] = cf_ltcl - rem
    applied["cf_ltcl_left"] = rem

    # Current-year leftovers only: the unabsorbed brought-forward balance is
    # already carried by its own prior-year row and must not be re-created.
    new_cf = {"stcl": stcl_left, "ltcl": ltcl_left}
    return stcg, ltcg, applied, new_cf, cyl


def _collect_112a_lots(summary: dict, warnings: list[str]) -> list[Schedule112ALot]:
    lots: list[Schedule112ALot] = []
    for a in summary.get("ltcg", {}).get("assets", []):
        if not a.get("ltcg_exempt_eligible"):
            continue
        for l in a.get("ltcg_lots", []):
            buy = date.fromisoformat(l["buy_date"])
            fmv = l.get("jan31_2018_price") or 0.0
            if buy <= date(2018, 1, 31) and not fmv:
                warnings.append(
                    f"No 31-Jan-2018 FMV for {a.get('asset_name')} lot bought {buy}; "
                    "grandfathering falls back to actual cost"
                )
            lots.append(Schedule112ALot(
                isin=a.get("isin") or "",
                name=a.get("asset_name") or "",
                units=l["units"],
                buy_date=buy,
                cost_per_unit=l["buy_price_per_unit"],
                sale_price_per_unit=l["sell_price_per_unit"],
                fmv_31jan2018_per_unit=fmv,
            ))
    return lots


def assemble_draft(inp: ReturnInput, summary: dict) -> ReturnDraft:
    warnings: list[str] = []

    salary = taxable_salary(inp)
    interest, interest_detail = other_interest_total(inp, summary)
    dividends = inp.other_income.dividends

    if not inp.salary:
        warnings.append("No Form 16 attached — salary is taken as zero")

    stcg_gross, ltcg_gross, stcg_loss, ltcg_loss = _gross_gains(summary)
    cf = summary.get("carryforward_balances", {})
    cf_stcl = sum(b["remaining_inr"] for b in cf.get("stcl", []))
    cf_ltcl = sum(b["remaining_inr"] for b in cf.get("ltcl", []))
    brought_forward = _brought_forward_rows(cf)

    stcg_net, ltcg_net, applied, new_cf, cyl = _apply_setoff(
        stcg_gross, ltcg_gross, stcg_loss, ltcg_loss, cf_stcl, cf_ltcl
    )

    buckets = IncomeBuckets(
        salary=salary,
        other_interest=interest,
        dividends=dividends,
        foreign_dividends=inp.foreign.dividends,
        stcg_slab=stcg_net["stcg_slab"],
        stcg_111a=stcg_net["stcg_111a"],
        ltcg_112a=ltcg_net["ltcg_112a"],
        ltcg_other_12_5=ltcg_net["ltcg_other_12_5"],
    )

    # Foreign income: the credit is capped by the *share of the slab tax* the
    # foreign dividends attract, so compute the tax once without it, then again
    # with it (the two always agree when there is no foreign income). When the
    # whole-liability cap bites, record the allowed figure on the row so Schedule
    # FSI, Schedule TR1 and Part B-TTI all report the same credit.
    chapter_via = chapter_via_total(inp)
    tax0 = compute_return_tax(
        buckets, inp.fy_label, regime=inp.regime, chapter_via_inr=chapter_via
    )
    foreign_income = _foreign_income_rows(inp, tax0)
    requested = sum(_min_relief(r) for r in foreign_income)
    tax = (
        compute_return_tax(
            buckets, inp.fy_label, regime=inp.regime,
            chapter_via_inr=chapter_via, ftc_inr=requested,
        )
        if requested else tax0
    )
    if requested and tax.ftc_inr < requested:
        for r in foreign_income:
            r["relief_inr"] = _min_relief(r) * tax.ftc_inr / requested

    # What the other regime would have charged. The credit actually allowed is
    # offered to both sides (each caps it at its own liability), so the chosen
    # regime's figure ties to `tax` above.
    regime_comparison = compare_regimes(
        buckets, inp.fy_label, chapter_via_inr=chapter_via, ftc_inr=tax.ftc_inr
    )
    if chapter_via and inp.regime != "old" and regime_comparison["better"] == "old":
        warnings.append(
            f"The Form 16 claims Rs {chapter_via:,.0f} of Chapter VI-A deductions, "
            f"which the new regime forgoes — the old regime would cost "
            f"Rs {regime_comparison['saving_inr']:,.0f} less"
        )

    lots = _collect_112a_lots(summary, warnings)
    schedule = build_schedule_112a(lots)
    # Schedule 112A covers only listed-equity / equity-MF LTCG, so it must tie to
    # the 112A-eligible gains alone — not to other LTCG (property, US stock, ...).
    if lots and schedule.balance != round(ltcg_gross["ltcg_112a"]):
        warnings.append(
            "Schedule 112A total does not tie to the portfolio's 112A LTCG — review the lots"
        )

    normal_income = salary + interest + dividends + stcg_net["stcg_slab"]
    total_income = normal_income + sum(stcg_net.values()) + sum(ltcg_net.values())
    foreign_assets = _foreign_asset_rows(inp, summary, inp.fy_label, warnings)
    has_foreign_assets = bool(foreign_assets)
    has_foreign_income = bool(inp.foreign.dividends)
    sel = select_form(FormSelectionInput(
        residential_status=inp.residential_status,
        total_income=total_income,
        ltcg_112a=sum(a.get("gain", 0.0) for a in summary.get("ltcg", {}).get("assets", [])
                      if a.get("ltcg_exempt_eligible") and a.get("gain", 0.0) > 0),
        stcg_111a=stcg_gross["stcg_111a"],
        other_capital_gains=ltcg_gross["ltcg_other_12_5"] + stcg_gross["stcg_slab"],
        has_foreign_assets=has_foreign_assets,
        has_foreign_income=has_foreign_income,
        has_carry_forward_losses=bool(cf_stcl or cf_ltcl or new_cf["stcl"] or new_cf["ltcl"]),
    ))

    return ReturnDraft(
        member_id=inp.member_id,
        fy_label=inp.fy_label,
        ay_label=inp.ay_label,
        form=sel.form,
        form_reasons=sel.reasons,
        salary_taxable=salary,
        buckets=asdict(buckets),
        gross={
            **stcg_gross,
            **ltcg_gross,
            "stcg_loss": stcg_loss,
            "ltcg_loss": ltcg_loss,
        },
        tax=asdict(tax),
        schedule_112a=asdict(schedule),
        setoff=applied,
        carryforward={"brought_forward": brought_forward,
                      "created_this_year": new_cf},
        cyl=cyl,
        foreign_assets=foreign_assets,
        foreign_income=foreign_income,
        regime_comparison=regime_comparison,
        warnings=warnings,
    )
