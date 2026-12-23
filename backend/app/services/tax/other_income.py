"""Income the tracker cannot see: salary, rent, other. Every source says what it knows per year; the first in
`SOURCES` that knows a kind wins. A new source (AIS, say) is a class here and a place in the list.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Protocol

from app.engine.itr.rules import income_tax_rules
from app.engine.itr.salary import salary_parts
from app.repositories.unit_of_work import UnitOfWork
from app.schemas.itr_models import ReturnInput

logger = logging.getLogger(__name__)

KINDS = ("SALARY", "RENT", "OTHER")
REPEATS = ("SALARY", "RENT")        # last year's stands in until this year's is known
UNSPLIT = "UNSPLIT"                 # what a typed total holds beyond the tracked income: treated as salary
RENT_DEDUCTION_PCT = 30             # allowed for repairs and collection, whatever was spent


@dataclass(frozen=True)
class IncomeLine:
    kind: str
    amount_inr: float
    taxable_inr: float
    source: str                     # TYPED or FORM16
    fy: str                         # the year it was given for


class IncomeSource(Protocol):
    def by_year(self, uow: UnitOfWork, member_id: int) -> dict[str, dict[str, IncomeLine]]:
        """What it knows: year → kind → line."""


class Form16Source:
    """Salary of the Form 16s attached to a return."""

    def by_year(self, uow, member_id):
        out = {}
        for record in uow.itr_returns.list_by_member(member_id):
            if not record.input_json:
                continue
            try:
                parts = salary_parts(ReturnInput.model_validate_json(record.input_json), "new")
            except ValueError:
                logger.warning("Return %s cannot be read: its salary is left out of the estimate", record.id)
                continue
            if parts.net or parts.gross:
                out[record.fy_label] = {"SALARY": IncomeLine("SALARY", float(parts.gross or parts.net), float(parts.net), "FORM16", record.fy_label)}
        return out


class TypedSource:
    """Rough yearly figures the member typed."""

    def by_year(self, uow, member_id):
        out: dict[str, dict[str, IncomeLine]] = {}
        for item in uow.income_items.list_by_member(member_id):
            amount = item.amount_inr / 100
            out.setdefault(item.fy_label, {})[item.kind] = IncomeLine(item.kind, amount, _taxable(item.kind, amount, item.fy_label), "TYPED", item.fy_label)
        return out


SOURCES: tuple[IncomeSource, ...] = (Form16Source(), TypedSource())


def _taxable(kind: str, amount: float, fy: str) -> float:
    if kind == "SALARY":
        return max(0.0, amount - income_tax_rules(fy).get("standard_deduction_inr", 0))
    if kind == "RENT":
        return amount * (100 - RENT_DEDUCTION_PCT) / 100
    return amount


def other_income(uow: UnitOfWork, member_id: int, fy: str, tracked: Callable[[str], float]) -> list[IncomeLine]:
    """The year's lines. ``tracked`` gives a year's income from holdings, which a typed total includes."""
    known: dict[str, dict[str, IncomeLine]] = {}
    for source in SOURCES:
        for year, lines in source.by_year(uow, member_id).items():
            for kind, line in lines.items():
                known.setdefault(year, {}).setdefault(kind, line)
    totals = {p.fy_label: p.total_income_inr for p in uow.member_tax_profiles.list_by_member(member_id)}

    found: dict[str, IncomeLine] = {}
    for year in sorted((y for y in {*known, *totals} if y <= fy), reverse=True):
        if year not in known:
            if not found:
                rest = max(0.0, totals[year] - tracked(year))
                found[UNSPLIT] = IncomeLine(UNSPLIT, rest, rest, "TYPED", year)
            break           # a total covers every kind: nothing older is looked at
        for kind, line in known[year].items():
            if year == fy or kind in REPEATS:
                found.setdefault(kind, line)
        if all(kind in found for kind in REPEATS):
            break
    return [found[k] for k in (*KINDS, UNSPLIT) if k in found and found[k].amount_inr > 0]
