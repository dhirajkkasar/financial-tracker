"""Assemble an ITR draft from portfolio gains + the per-year input document.

Pure: takes the ``ReturnInput`` and the ``TaxService.get_tax_summary`` dict and
returns a serialisable :class:`ReturnDraft`. No DB access — the ``ItrService``
orchestrates persistence.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date

from typing import Optional

from app.engine.capital_gains import BUCKETS, apply_setoff, whole_rupees
from app.engine.itr.comparison import LOSSES, compare, uses_theirs
from app.engine.itr.prefill import usable_losses
from app.engine.itr.ay import fy_to_ay
from app.engine.itr.foreign_holdings import FOREIGN_ASSET_TYPES
from app.engine.itr.form_selector import FormSelectionInput, select_form
from app.engine.itr.schedule_112a import Schedule112ALot, build_schedule_112a
from app.engine.itr import assets_liabilities, deductions, identity, schedule_taxes_paid
from app.engine.itr.portfolio_facts import split_dividends, split_gains
from app.engine.itr.salary import new_regime_exemption, salary_parts
from app.engine.itr.tax_compute import (
    IncomeBuckets,
    compare_regimes,
    compute_return_tax,
)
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
    # Foreign shares the portfolio shows as held in the Schedule FA window.
    foreign_holdings: list = field(default_factory=list)
    # Dividends by the form's advance-tax periods; empty when the dates are not known.
    dividend_periods: dict = field(default_factory=dict)
    # The same for what is left of each class of gains after losses (Schedule CG, table F).
    gain_periods: dict = field(default_factory=dict)
    # Taxable EPF interest; part of buckets["other_interest"], but the forms have their own cell for it.
    provident_fund_interest: float = 0.0
    # Gold bond (SGB) coupons, also part of it; the forms report them under other interest.
    bond_interest: float = 0.0
    # Holdings at cost on 31 March, to pre-fill Schedule AL; and whether it is owed.
    portfolio_assets: dict = field(default_factory=dict)
    needs_assets_liabilities: bool = False
    warnings: list[str] = field(default_factory=list)
    # Each figure beside the department's, when its pre-filled file was added
    comparison: list = field(default_factory=list)
    # The subset of warnings that must be resolved before a JSON may be generated.
    blockers: list[str] = field(default_factory=list)

    def to_json_dict(self) -> dict:
        return asdict(self)


# ── Income composition ────────────────────────────────────────────────────────

def taxable_salary(inp: ReturnInput) -> float:
    """Salary income across Form 16s, as the chosen regime taxes it."""
    return float(salary_parts(inp, inp.regime).net)


def _salary_warnings(inp: ReturnInput) -> list[str]:
    out = []
    for f in inp.salary:
        who = f.employer_name or "An employer"
        dropped = f.exemptions_10 - new_regime_exemption(f)
        if inp.regime == "new" and dropped > 0:
            out.append(
                f"{who}: Rs {dropped:,.0f} of the Form 16's exemptions is not allowed under the new regime. "
                "If part of it is gratuity, leave encashment or similar, enter that part"
            )
        elif inp.regime == "old" and f.gross_salary and not f.opted_out_115bac and not f.exemptions_10:
            out.append(f"{who}: the Form 16 shows no exemptions; add HRA or LTA if you can claim them")
    return out


def other_interest_total(inp: ReturnInput, summary: dict) -> tuple[float, dict]:
    """Declared savings/other interest + FD/RD interest and taxable EPF interest from the portfolio."""
    oi = inp.other_income
    fd_interest = epf_interest = bond_interest = 0.0
    for a in summary.get("interest", {}).get("assets", []):
        if a.get("asset_type") == "EPF":
            epf_interest += a.get("interest", 0.0)
        elif a.get("asset_type") == "SGB":
            bond_interest += a.get("interest", 0.0)
        else:
            fd_interest += a.get("interest", 0.0)
    epf_interest, bond_interest = whole_rupees(epf_interest), whole_rupees(bond_interest)
    term_deposit = (
        oi.term_deposit_interest_override
        if oi.term_deposit_interest_override is not None
        else fd_interest
    )
    total = (oi.savings_interest + oi.other_interest + oi.interest_on_it_refund + term_deposit
             + epf_interest + bond_interest)
    return total, {"fd_interest": fd_interest, "term_deposit_used": term_deposit, "epf_interest": epf_interest,
                   "bond_interest": bond_interest}


def _bucket(term: str, asset: dict) -> str:
    """The rate bucket of one asset's ``term`` ("stcg" or "ltcg") gain."""
    if asset.get("is_slab"):
        # Includes "long-term" gains taxed at slab: deemed short-term (s.50AA).
        return "stcg_slab"
    if term == "stcg":
        return "stcg_111a"
    return "ltcg_112a" if asset.get("ltcg_exempt_eligible") else "ltcg_other_12_5"


def _gain_periods(summary: dict, buckets: IncomeBuckets, fy_label: str, warnings: list[str]) -> dict:
    """Each class of gains the form splits by period, after every set-off."""
    dated: dict[str, list] = {"stcg_111a": [], "stcg_slab": [], "ltcg": []}
    undated = []
    for term in ("stcg", "ltcg"):
        for a in summary.get(term, {}).get("assets", []):
            bucket = _bucket(term, a)
            sales = a.get("dated") or []
            dated["ltcg" if bucket.startswith("ltcg") else bucket] += sales
            if a.get("gain", 0.0) - sum(g for _, g in sales) > 1:
                undated.append(a.get("asset_name") or "?")
    left = {
        "stcg_111a": buckets.stcg_111a, "stcg_slab": buckets.stcg_slab,
        "ltcg": buckets.ltcg_112a + buckets.ltcg_other_12_5,
    }
    if undated and any(left.values()):
        warnings.append(
            f"The sale date of {', '.join(undated)} is not known: its gain is shown in the first period of "
            "Schedule CG, table F. Correct it in the utility if you owe interest for late advance tax"
        )
    return {k: split_gains(dated[k], round(left[k]), int(fy_label[:4])) for k in dated}


def _bucket_gains(summary: dict, warnings: list[str]) -> tuple[dict, dict, dict]:
    """(gains, losses, sales) per rate bucket; losses are positive numbers.

    ``sales`` holds the consideration Schedule CG reports, and the part of it from
    foreign shares (which the form treats as unquoted).
    """
    gains = dict.fromkeys(BUCKETS, 0.0)
    losses = dict.fromkeys(BUCKETS, 0.0)
    sales = {b: {"sale": 0.0, "foreign": 0.0} for b in BUCKETS}
    for term in ("stcg", "ltcg"):
        for a in summary.get(term, {}).get("assets", []):
            bucket = _bucket(term, a)
            gain = a.get("gain", 0.0)
            (gains if gain >= 0 else losses)[bucket] += abs(gain)
            sale = a.get("sale_value")
            if sale is None:
                # Only the gain is known; report it without inventing a sale price.
                sale = max(0.0, gain)
                if gain and "sale_value" in a:
                    warnings.append(
                        f"Sale value and cost of {a.get('asset_name') or '?'} are not known — "
                        "Schedule CG shows only the gain; correct it before filing"
                    )
            sales[bucket]["sale"] += sale
            if a.get("asset_type") in FOREIGN_ASSET_TYPES:
                sales[bucket]["foreign"] += sale
    return (
        {k: whole_rupees(v) for k, v in gains.items()},
        {k: whole_rupees(v) for k, v in losses.items()},
        {k: {n: whole_rupees(x) for n, x in v.items()} for k, v in sales.items()},
    )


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
    inp: ReturnInput, summary: dict, fy_label: str, warnings: list[str],
    holdings: list[dict], blockers: list[str],
) -> list[dict]:
    """Schedule FA rows from the input's foreign-holding overrides.

    Any holding the portfolio shows in the window without complete details is a
    blocker: an undisclosed foreign asset is penalised even when no tax is due.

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

    def _keys(ov: dict) -> set[str]:
        return {
            str(ov.get(k) or "").strip().lower() for k in ("asset", "entity", "name")
        } - {""}

    def _matches(h: dict) -> list[dict]:
        ids = {h["name"].strip().lower(), h["identifier"].strip().lower()} - {""}
        return [ov for ov in inp.foreign.fa_asset_overrides if ids & _keys(ov)]

    # One row for a holding: facts the portfolio knows need not be typed again.
    # (Several rows are lots, so whole-holding figures would double count.)
    known = {id(m[0]): h for h in holdings if len(m := _matches(h)) == 1}

    for ov in inp.foreign.fa_asset_overrides:
        entity = str(ov.get("entity") or ov.get("name") or ov.get("asset") or "").strip()
        holding = known.get(id(ov), {})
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
            "acquire_date": str(ov.get("acquire_date") or holding.get("first_acquired") or ""),
            "initial": _amount("initial") if "initial" in ov
            else whole_rupees(holding.get("initial_inr", 0.0)),
            "peak": _amount("peak"),
            "closing": _amount("closing"),
            "gross_paid": _amount("gross_paid"),
            "gross_proceeds": _amount("gross_proceeds") if "gross_proceeds" in ov
            else whole_rupees(holding.get("gross_proceeds_inr", 0.0)),
        })
        covered |= _keys(ov)
        if "NA" in (rows[-1]["address"], rows[-1]["zip_code"]):
            warnings.append(
                f"Schedule FA: the address and ZIP code of {entity or 'a foreign company'} "
                "are missing — they would be filed as 'NA'"
            )

    for h in holdings:
        matched = _matches(h)
        covered |= {h["name"].strip().lower()}
        complete = matched and all(float(ov.get("peak") or 0) > 0 for ov in matched) and (
            h["units_closing"] <= 1e-6
            or any(float(ov.get("closing") or 0) > 0 for ov in matched)
        )
        if not complete:
            blockers.append(
                f"Schedule FA: {h['name']} was held in calendar year {as_of.year} "
                f"({h['units_closing']:g} units on {as_of.isoformat()}) — enter "
                "its peak and closing value for that year"
            )
    if inp.foreign.dividends and not rows and not holdings:
        blockers.append(
            "Schedule FA: a foreign dividend is reported but no foreign asset is — "
            "add the shares that paid it"
        )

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


def _employer_warnings(inp: ReturnInput, vests: float) -> list[str]:
    out = [
        f"{f.employer_name or 'An employer'}: enter the employer's address, city, state and PIN"
        for f in inp.salary
        if f.gross_salary and not (f.employer_address and f.employer_city and f.employer_state_code and f.employer_pin)
    ]
    stated = sum(f.perquisites for f in inp.salary)
    # Monthly USD/INR rates differ a little from the employer's vest-date rate.
    if vests and inp.salary and abs(vests - stated) > 0.02 * max(vests, stated):
        out.append(
            f"Shares that vested come to Rs {vests:,.0f} in your portfolio but the Form 16 has Rs {stated:,.0f} of "
            "perquisites. Other perquisites, or shares held back for tax, can explain it; the Form 16 figure is used"
        )
    return out


def assemble_draft(
    inp: ReturnInput, summary: dict, foreign_holdings: Optional[list[dict]] = None, portfolio: Optional[dict] = None,
) -> ReturnDraft:
    warnings: list[str] = []
    blockers: list[str] = []
    portfolio = portfolio or {}
    # Only an ordinary resident owes Schedule FA.
    holdings = list(foreign_holdings or []) if inp.residential_status == "RES" else []

    salary = taxable_salary(inp)
    interest, interest_detail = other_interest_total(inp, summary)
    salary, interest = whole_rupees(salary), whole_rupees(interest)
    dividends = whole_rupees(inp.other_income.dividends)
    foreign_dividends = whole_rupees(inp.foreign.dividends)

    if not inp.salary:
        warnings.append("No Form 16 attached — salary is taken as zero")
    warnings.extend(_salary_warnings(inp))
    warnings.extend(_employer_warnings(inp, portfolio.get("vests", 0.0)))

    received = portfolio.get("dividends") or {}
    dividend_periods = split_dividends(
        int(dividends + foreign_dividends), inp.other_income.dividend_quarters,
        {} if foreign_dividends else received,
    )
    if dividends + foreign_dividends and not dividend_periods:
        warnings.append("Enter when the dividends were received: the form splits them by period")
    if sum(received.values()) >= 1 and not dividends:
        warnings.append(
            f"Your portfolio shows Rs {sum(received.values()):,.0f} of dividends but the return declares none"
        )

    gains, losses, sales = _bucket_gains(summary, warnings)
    # Opening balances: the summary's closing ones have already been set off.
    cf = summary.get("carryforward_opening", summary.get("carryforward_balances", {}))
    cf_stcl = sum(b["remaining_inr"] for b in cf.get("stcl", []))
    cf_ltcl = sum(b["remaining_inr"] for b in cf.get("ltcl", []))
    brought_forward = _brought_forward_rows(cf)
    comparison = compare(
        inp, deposits=whole_rupees(interest_detail["term_deposit_used"]), bonds=interest_detail["bond_interest"],
        losses={"stcl": cf_stcl, "ltcl": cf_ltcl},
    )
    for key in LOSSES:
        if uses_theirs(inp, key):
            theirs = [x for x in usable_losses(inp.prefill, inp.ay_label) if x.loss_type == key.upper()]
            brought_forward = [r for r in brought_forward if r["loss_type"] != key.upper()] + [
                {**x.model_dump(), "remaining": x.amount} for x in theirs]
    cf_stcl, cf_ltcl = (sum(r["remaining"] for r in brought_forward if r["loss_type"] == t) for t in ("STCL", "LTCL"))
    for row in comparison:
        if row["key"] in LOSSES and row["used"] == row["theirs"] and abs(row["ours"] - row["theirs"]) > 1:
            warnings.append(
                f"{row['label']}: the department has Rs {row['theirs']:,.0f} of losses but your own records have "
                f"Rs {row['ours']:,.0f}. The return uses the department's figure; you can choose yours in Review"
            )

    # Schedule 112A rounds every lot, so its total can differ from the summed gain by
    # a few rupees; the schedule's figure is the one filed (rule 134).
    lots = _collect_112a_lots(summary, warnings)
    schedule = build_schedule_112a(lots)
    if lots:
        drift = schedule.balance - (gains["ltcg_112a"] - losses["ltcg_112a"])
        if abs(drift) > max(2, len(lots)):
            warnings.append(
                "Schedule 112A total does not tie to the portfolio's 112A LTCG — review the lots"
            )
        elif drift:
            (gains if drift > 0 else losses)["ltcg_112a"] += abs(drift)

    stcg_net, ltcg_net, applied, new_cf, cyl, net = apply_setoff(
        gains, losses, whole_rupees(cf_stcl), whole_rupees(cf_ltcl)
    )

    buckets = IncomeBuckets(
        salary=salary,
        other_interest=interest,
        dividends=dividends,
        foreign_dividends=foreign_dividends,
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
    allowed = {regime: sum(deductions.allowed_for(inp, regime).values()) for regime in ("new", "old")}
    chapter_via = allowed[inp.regime]
    resident = inp.residential_status != "NRI"
    tax0 = compute_return_tax(
        buckets, inp.fy_label, regime=inp.regime, chapter_via_inr=chapter_via,
        resident=resident, individual=not inp.is_huf,
    )
    foreign_income = _foreign_income_rows(inp, tax0)
    requested = sum(_min_relief(r) for r in foreign_income)
    tax = (
        compute_return_tax(
            buckets, inp.fy_label, regime=inp.regime,
            chapter_via_inr=chapter_via, ftc_inr=requested, resident=resident, individual=not inp.is_huf,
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
        buckets, inp.fy_label, chapter_via=allowed,
        salary={regime: salary_parts(inp, regime).net for regime in ("new", "old")}, ftc_inr=tax.ftc_inr, resident=resident, individual=not inp.is_huf,
    )
    forgone = allowed["old"] - allowed["new"]
    if forgone > 0 and inp.regime == "new" and regime_comparison["better"] == "old":
        warnings.append(
            f"The new regime forgoes Rs {forgone:,.0f} of Chapter VI-A deductions: the old regime would cost "
            f"Rs {regime_comparison['saving_inr']:,.0f} less"
        )
    if inp.regime == "old":
        warnings.extend(deductions.notes(inp))
    if unused := deductions.unused_reported(inp):
        warnings.append(unused)

    normal_income = salary + interest + dividends + foreign_dividends
    total_income = normal_income + sum(stcg_net.values()) + sum(ltcg_net.values())
    foreign_assets = _foreign_asset_rows(inp, summary, inp.fy_label, warnings, holdings, blockers)
    blockers.extend(schedule_taxes_paid.problems(inp))
    warnings.extend(
        schedule_taxes_paid.undeclared_income(inp, interest, dividends + foreign_dividends)
    )
    if (inp.ais or inp.prefill) and interest_detail["fd_interest"] - interest_detail["term_deposit_used"] > 1:
        warnings.append(
            f"Your portfolio shows Rs {interest_detail['fd_interest']:,.0f} of deposit interest but the return uses "
            f"Rs {interest_detail['term_deposit_used']:,.0f}: check whether a bank left some out of its report to the department"
        )
    if interest_detail["epf_interest"] and inp.other_income.other_interest:
        warnings.append(
            f"The return includes Rs {interest_detail['epf_interest']:,.0f} of taxable provident fund interest from your portfolio: "
            "take it out of \"other interest\" if you entered it there too"
        )
    if interest_detail["bond_interest"] and inp.other_income.other_interest:
        warnings.append(
            f"The return includes Rs {interest_detail['bond_interest']:,.0f} of gold bond interest from your portfolio: "
            "take it out of \"other interest\" if you entered it there too"
        )
    needs_al = assets_liabilities.required(inp.fy_label, tax.total_income)
    if needs_al:
        blockers.extend(assets_liabilities.problems(inp))
        if inp.assets_liabilities and not any(p.amount for p in inp.assets_liabilities.immovable):
            warnings.append("Schedule AL: the official utility will ask whether you own immovable property. The file has "
                            "no place for a No, so answer it there")
    warnings.extend(identity.notes(inp))
    warnings.extend(blockers)
    has_foreign_assets = bool(foreign_assets or holdings)
    has_foreign_income = bool(inp.foreign.dividends)
    sel = select_form(FormSelectionInput(
        residential_status=inp.residential_status,
        is_huf=inp.is_huf,
        total_income=total_income,
        ltcg_112a=sum(a.get("gain", 0.0) for a in summary.get("ltcg", {}).get("assets", [])
                      if a.get("ltcg_exempt_eligible") and a.get("gain", 0.0) > 0),
        stcg_111a=gains["stcg_111a"],
        # ITR-1 has no cell for a capital loss, even one fully set off.
        other_capital_gains=gains["ltcg_other_12_5"] + gains["stcg_slab"] + sum(losses.values()),
        has_foreign_assets=has_foreign_assets,
        has_foreign_income=has_foreign_income,
        has_carry_forward_losses=bool(cf_stcl or cf_ltcl or new_cf["stcl"] or new_cf["ltcl"]),
        has_unlisted_shares=inp.unlisted_shares,
        is_director=inp.company_director,
    ))
    basic_pay = deductions.basic_pay_problems(inp)
    warnings.extend(basic_pay)
    if sel.form == "ITR2":          # ITR-1 has no cell for it
        blockers.extend(basic_pay)

    return ReturnDraft(
        member_id=inp.member_id,
        fy_label=inp.fy_label,
        ay_label=inp.ay_label,
        form=sel.form,
        form_reasons=sel.reasons,
        salary_taxable=salary,
        buckets=asdict(buckets),
        gross={
            **gains,
            "stcg_loss": losses["stcg_111a"] + losses["stcg_slab"],
            "ltcg_loss": losses["ltcg_112a"] + losses["ltcg_other_12_5"],
            "net": net,          # signed, per bucket — Schedule CG's own figures
            "sales": sales,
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
        foreign_holdings=holdings,
        comparison=comparison,
        dividend_periods=dividend_periods,
        gain_periods=_gain_periods(summary, buckets, inp.fy_label, warnings),
        provident_fund_interest=interest_detail["epf_interest"],
        bond_interest=interest_detail["bond_interest"],
        portfolio_assets=portfolio.get("assets") or {},
        needs_assets_liabilities=needs_al,
        warnings=warnings,
        blockers=blockers,
    )
