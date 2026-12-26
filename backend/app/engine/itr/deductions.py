"""Chapter VI-A: what is claimed, and what each regime allows of it.

Sections are keyed by the official schema's names (``Section80C``). The limits
live in each year's rules file. Senior-citizen limits are not applied to the
taxpayer, only to their parents (80D).
"""
from __future__ import annotations

from app.engine.itr.rounding import rupees
from app.engine.itr.rules import income_tax_rules

# Sections the official form wants itemised in a schedule this app does not fill.
NEED_OWN_SCHEDULE = {
    "Section80G", "Section80GGA", "Section80GGC", "Section80DD", "Section80U",
    "Section80E", "Section80EE", "Section80EEA", "Section80EEB",
}


def claims(inp) -> dict[str, float]:
    """Every claim, by section. A typed claim replaces the Form 16's figure."""
    out: dict[str, float] = {}
    for form in inp.salary:
        for section, amount in form.chapter_via.items():
            out[section] = out.get(section, 0.0) + float(amount or 0.0)
    typed = inp.deductions
    if rows := [r for r in typed.section_80c if r.amount]:
        out["Section80C"] = sum(r.amount for r in rows)
    if health := _health_spend(typed.health):
        out["Section80D"] = health
    out |= {k: v for k, v in typed.other.items() if v}
    # Needs no claim from the taxpayer: the interest is already on the return.
    if inp.other_income.savings_interest and "Section80TTA" not in out:
        out["Section80TTA"] = inp.other_income.savings_interest
    return {k: v for k, v in out.items() if v}


def _health_spend(h) -> float:
    return h.self_premium + h.self_checkup + h.parents_premium + h.parents_checkup


def health_allowed(h) -> tuple[int, int, int, int]:
    """``(self, parents, checkup counted for self, for parents)`` under s.80D."""
    checkup_self = min(5_000, rupees(h.self_checkup))
    checkup_parents = min(5_000 - checkup_self, rupees(h.parents_checkup))
    return (
        min(25_000, rupees(h.self_premium) + checkup_self),
        min(50_000 if h.parents_senior else 25_000, rupees(h.parents_premium) + checkup_parents),
        checkup_self, checkup_parents,
    )


def allowed_for(inp, regime: str) -> dict[str, int]:
    """The claims this regime allows, each within its limit."""
    basic = [f.basic_salary for f in inp.salary if f.basic_salary is not None]
    pay = sum(basic) if basic else sum(f.gross_salary - f.perquisites - f.profits_in_lieu for f in inp.salary)
    out = limit_claims(
        claims(inp), inp.fy_label, regime, pay=pay, is_huf=inp.is_huf,
        savings_interest=inp.other_income.savings_interest,
    )
    if "Section80D" in out and _health_spend(inp.deductions.health):
        out["Section80D"] = sum(health_allowed(inp.deductions.health)[:2])
    return out


def limit_claims(
    declared: dict[str, float], fy_label: str, regime: str, *,
    pay: float = 0.0, savings_interest: float | None = None, is_huf: bool = False, **rules_dir,
) -> dict[str, int]:
    rules = income_tax_rules(fy_label, "new", **rules_dir)
    limits = rules.get("chapter_via_limits") or {}
    allowed = {k: rupees(v) for k, v in declared.items() if v and k != "TotalChapVIADeductions"}
    if regime == "new":
        allowed = {k: v for k, v in allowed.items() if k in (rules.get("new_regime_chapter_via") or [])}
    if is_huf:
        allowed = {k: v for k, v in allowed.items() if k not in (limits.get("individuals_only") or [])}

    for section, cap in (limits.get("flat") or {}).items():
        if section in allowed:
            allowed[section] = min(allowed[section], cap)
    if "Section80TTA" in allowed and savings_interest is not None:
        allowed["Section80TTA"] = min(allowed["Section80TTA"], rupees(savings_interest))
    # The limit is a share of basic pay plus DA, which Form 16 does not state. Until the
    # taxpayer does, total pay is the most that can be, and the return waits (basic_pay_problems).
    pct = (limits.get("employer_nps_pct_of_pay") or {}).get(regime)
    if pct and pay > 0 and "Section80CCDEmployer" in allowed:
        allowed["Section80CCDEmployer"] = min(allowed["Section80CCDEmployer"], rupees(pay * pct / 100))
    if shared := limits.get("shared"):          # s.80CCE
        allowed |= fit({s: allowed[s] for s in shared["sections"] if s in allowed}, shared["cap"])
    return {k: v for k, v in allowed.items() if v}


def employer_nps(inp) -> list[int]:
    """The employer's NPS in each salary. It is part of the salary before it is deducted."""
    left = rupees(claims(inp).get("Section80CCDEmployer", 0.0))
    out = []
    for f in inp.salary:                    # a typed total can be less than the Form 16s add up to
        out.append(min(left, rupees(f.chapter_via.get("Section80CCDEmployer", 0.0))))
        left -= out[-1]
    if out:                                 # the rest was typed on the return, not read from a Form 16
        out[0] += left
    return out


def basic_pay_problems(inp) -> list[str]:
    """The utility allows employer NPS only against the basic pay the return states; without it, nothing."""
    found = []
    for form, nps in zip(inp.salary, employer_nps(inp)):
        who = form.employer_name or "your employer"
        if form.basic_salary is None and nps:
            found.append(f"Enter the basic pay for the year from {who} (with dearness allowance, on your payslips; this Form 16 does not list it): "
                         "the deduction for the employer's NPS is limited to a share of it")
        elif (form.basic_salary or 0) > max(0.0, form.gross_salary - form.perquisites - form.profits_in_lieu):
            found.append(f"The basic pay from {who} is more than the salary itself")
    return found


def fit(allowed: dict[str, int], available: float) -> dict[str, int]:
    """Trim the last sections so the total stays within ``available``."""
    out, left = {}, rupees(max(0.0, available))
    for section, amount in allowed.items():
        out[section] = min(amount, left)
        left -= out[section]
    return out


def unused_reported(inp) -> str | None:
    """Deductions in the pre-filled file that this return leaves out, though its regime allows them."""
    if not inp.prefill:
        return None
    claimed = claims(inp)
    missed = {k: v for k, v in inp.prefill.deductions.items() if v and not claimed.get(k)}
    if inp.regime == "new":
        kept = income_tax_rules(inp.fy_label, "new").get("new_regime_chapter_via") or []
        missed = {k: v for k, v in missed.items() if k in kept}
    if not missed:
        return None
    named = ", ".join(
        f"{k.removeprefix('Section').replace('Employer', ' (employer)')} Rs {v:,.0f}" for k, v in missed.items())
    return f"Your employer reported deductions this return does not use: {named}. Add them under Deductions if you can prove them"


def notes(inp) -> list[str]:
    """What the taxpayer must still supply for the old regime's schedules."""
    found = []
    claimed, typed = claims(inp), inp.deductions
    if claimed.get("Section80C") and not (
        typed.section_80c and all(r.reference.strip() for r in typed.section_80c if r.amount)
    ):
        found.append("80C: enter each payment with its policy, account or receipt number; the form asks for them")
    h = typed.health
    if claimed.get("Section80D") and not (
        _health_spend(h)
        and (not h.self_premium or (h.self_insurer and h.self_policy))
        and (not h.parents_premium or (h.parents_insurer and h.parents_policy))
    ):
        found.append("80D: enter the health insurer and policy number; the form asks for them")
    if listed := sorted(s.removeprefix("Section") for s in claimed if s in NEED_OWN_SCHEDULE):
        found.append(
            f"{', '.join(listed)}: the form wants details this app does not collect; "
            "add them in the official utility after importing the file"
        )
    return found


# ── the form's own schedules ──────────────────────────────────────────────────

def schedules(inp) -> dict[str, dict]:
    """Schedule 80C and Schedule 80D, when the taxpayer gave the details."""
    out = {}
    if rows := [r for r in inp.deductions.section_80c if r.amount and r.reference.strip()]:
        out["Schedule80C"] = {
            "Schedule80CDtls": [
                {"Amount": rupees(r.amount), "IdentificationNo": r.reference.strip()[:50]} for r in rows
            ],
            "TotalAmt": sum(rupees(r.amount) for r in rows),
        }
    h = inp.deductions.health
    if _health_spend(h):
        own, parents, checkup_self, checkup_parents = health_allowed(h)
        senior = "SrCtzn" if h.parents_senior else ""
        block = {
            "SeniorCitizenFlag": "N" if h.self_premium or h.self_checkup else "S",
            "SelfAndFamily": own,
            "HealthInsPremSlfFam": rupees(h.self_premium),
            "PrevHlthChckUpSlfFam": checkup_self,
            "SelfAndFamilySeniorCitizen": 0,
            "ParentsSeniorCitizenFlag": (
                ("Y" if h.parents_senior else "N") if h.parents_premium or h.parents_checkup else "P"
            ),
            "Parents": 0 if h.parents_senior else parents,
            "ParentsSeniorCitizen": parents if h.parents_senior else 0,
            f"HlthInsPremParents{senior}": rupees(h.parents_premium),
            f"PrevHlthChckUpParents{senior}": checkup_parents,
            "EligibleAmountOfDedn": own + parents,
        }
        for cell, premium, insurer, policy in (
            ("Sec80DSelfFamHIDtls", h.self_premium, h.self_insurer, h.self_policy),
            (f"Sec80DParents{senior}HIDtls", h.parents_premium, h.parents_insurer, h.parents_policy),
        ):
            if premium and insurer.strip() and policy.strip():
                block[cell] = {
                    "Sch80DInsDtls": [{"InsurerName": insurer.strip()[:125], "PolicyNo": policy.strip()[:75],
                                       "HealthInsAmt": rupees(premium)}],
                    "TotalPayments": rupees(premium),
                }
        out["Schedule80D"] = {"Sec80DSelfFamSrCtznHealth": block}
    return out
