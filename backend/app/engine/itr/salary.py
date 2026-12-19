"""Salary income as each regime taxes it.

The regimes differ in the standard deduction, professional tax and the exemptions
under section 10, so the same Form 16s give two different figures.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.engine.itr.rounding import rupees
from app.engine.itr.rules import income_tax_rules


@dataclass
class SalaryParts:
    gross: int = 0
    exempt: int = 0
    standard: int = 0
    professional: int = 0
    net: int = 0
    by_employer: list[int] = field(default_factory=list)     # net, one per Form 16


def new_regime_exemption(form) -> float:
    """What stays exempt under s.115BAC.

    A Form 16 prepared under the old regime mostly lists exemptions the new one
    withdraws (HRA, LTA), so nothing is assumed unless the taxpayer states it.
    """
    if form.exemptions_10_new_regime is not None:
        return form.exemptions_10_new_regime
    return 0.0 if form.opted_out_115bac else form.exemptions_10


def salary_parts(inp, regime: str) -> SalaryParts:
    # One standard deduction per taxpayer, however many employers.
    left = rupees(income_tax_rules(inp.fy_label, regime).get("standard_deduction_inr", 0))
    out = SalaryParts()
    for f in inp.salary:
        if not f.gross_salary:
            # Only the final figure is known; it is already net of everything.
            net = rupees(f.total_taxable_income)
        else:
            gross = rupees(f.gross_salary)
            exempt = min(gross, rupees(f.exemptions_10 if regime == "old" else new_regime_exemption(f)))
            standard = min(left, gross - exempt)
            professional = min(rupees(f.professional_tax), gross - exempt - standard) if regime == "old" else 0
            left -= standard
            net = gross - exempt - standard - professional
            out.gross += gross
            out.exempt += exempt
            out.standard += standard
            out.professional += professional
        out.net += net
        out.by_employer.append(net)
    return out
