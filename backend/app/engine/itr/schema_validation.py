"""Validate a built ITR JSON document before it is written out.

Two layers, both must pass:

1. **Structural** — ``jsonschema.Draft4Validator`` against the bundled official
   schema (draft-04). The schema already rejects camelCase keys, missing required
   branches and bad enums/patterns.
2. **Semantic** — the tie-outs the schema cannot express (CBDT Validation Rules
   v1.0). We encode the ones the builder can violate today; more can be added as
   later phases populate more schedules.

A builder must never emit a document that fails here — the generator refuses to
write output when :attr:`ValidationReport.ok` is false.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from typing import Any

from jsonschema import Draft4Validator

from app.engine.itr.schema_loader import load_itr_schema

# (schedule, total key, row containers) — a non-zero total must have rows.
_ITEMISED = (
    ("ScheduleS", "TotIncUnderHeadSalaries", ("Salaries",)),
    ("Schedule112A", "Balance112A", ("Schedule112ADtls",)),
    ("ScheduleSI", "TotSplRateInc", ("SplCodeRateTax",)),
)

_CG_ROW_CONTAINERS = (
    ("ShortTermCapGainFor23", ("EquityMFonSTT", "SaleOnOtherAssets", "SaleofLandBuild")),
    ("LongTermCapGain23", ("SaleOfEquityShareUs112A", "SaleofAssetNADtls", "SaleofLandBuild")),
)


@dataclass(frozen=True)
class ValidationIssue:
    path: str
    message: str
    rule: str = "schema"


@dataclass
class ValidationReport:
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues

    def add(self, path: str, message: str, rule: str = "semantic") -> None:
        self.issues.append(ValidationIssue(path=path, message=message, rule=rule))

    def render(self) -> str:
        return "\n".join(f"[{i.rule}] {i.path}: {i.message}" for i in self.issues)


def _exact(node: Any) -> Any:
    """Floats as decimals: in binary, 39653.026 is "not" a multiple of 0.0001."""
    return json.loads(json.dumps(node), parse_float=Decimal)


@lru_cache(maxsize=None)
def _validator(ay_label: str, form: str) -> Draft4Validator:
    return Draft4Validator(_exact(load_itr_schema(ay_label, form)))


def validate_itr_json(doc: dict, ay_label: str, form: str = "ITR-2") -> ValidationReport:
    """Validate ``doc`` against the bundled schema + the semantic tie-out rules."""
    report = ValidationReport()
    for error in sorted(_validator(ay_label, form).iter_errors(_exact(doc)), key=lambda e: list(e.path)):
        report.add(
            path="/".join(str(p) for p in error.absolute_path),
            message=error.message,
            rule="schema",
        )

    itr = doc.get("ITR") or {}
    for node in (itr.get("ITR1"), (itr.get("ITR2") or {}).get("PartB_TTI")):
        if isinstance(node, dict):
            _check_taxes_paid(itr.get("ITR1") or itr["ITR2"], node, report)

    body = itr.get("ITR2")
    if isinstance(body, dict):
        _audit_itemisation(body, report)
        _check_totals(body, report)
        _check_cg_112a_tie(body, report)          # rule 134
        _check_cfl_bfla_tie(body, report)         # rules 234/235
        _check_schedule_fa(body, report)          # rule 746
    return report


# ── Semantic checks ───────────────────────────────────────────────────────────

def _num(node: dict, *keys: str) -> float:
    value: Any = node
    for key in keys:
        if not isinstance(value, dict):
            return 0.0
        value = value.get(key, 0)
    return float(value or 0)


# Part B cells -> the schedules (either form's) whose totals they carry.
_TAXES_PAID = (
    (("TDS",), (
        ("TDSonSalaries", "TotalTDSonSalaries"), ("ScheduleTDS1", "TotalTDSonSalaries"),
        ("TDSonOthThanSals", "TotalTDSonOthThanSals"), ("ScheduleTDS2", "TotalTDSonOthThanSals"),
        ("ScheduleTDS3Dtls", "TotalTDS3Details"), ("ScheduleTDS3", "TotalTDS3OnOthThanSal"),
    )),
    (("TCS",), (("ScheduleTCS", "TotalSchTCS"),)),
    (("AdvanceTax", "SelfAssessmentTax"), (
        ("TaxPayments", "TotalTaxPayments"), ("ScheduleIT", "TotalTaxPayments"))),
)


def _check_taxes_paid(body: dict, node: dict, report: ValidationReport) -> None:
    """Tax claimed as paid must be itemised in the schedules, and vice versa."""
    for cells, schedules in _TAXES_PAID:
        claimed = sum(_num(node, "TaxPaid", "TaxesPaid", c) for c in cells)
        listed = sum(_num(body, *path) for path in schedules)
        if claimed != listed:
            report.add(
                f"TaxPaid.TaxesPaid.{'+'.join(cells)}",
                f"{claimed:g} claimed but the schedules list {listed:g}",
            )


# Two places that must hold the same figure.
_SAME_FIGURE = (
    ("PartB-TI.Salaries", "ScheduleS.TotIncUnderHeadSalaries"),
    ("ScheduleCYLA.Salary.IncCYLA.IncOfCurYrUnderThatHead", "ScheduleS.TotIncUnderHeadSalaries"),
    ("PartB-TI.IncFromOS.TotIncFromOS", "ScheduleOS.IncChargeable"),
    ("ScheduleBFLA.IncomeOfCurrYrAftCYLABFLA", "PartB-TI.GrossTotalIncome"),
    ("PartB-TI.DeductionsUnderScheduleVIA", "ScheduleVIA.DeductUndChapVIA.TotalChapVIADeductions"),
)


def _check_totals(body: dict, report: ValidationReport) -> None:
    """The heads of income must carry through the schedules to total income."""
    def check(path: str, expected: float, slack: float = 0) -> None:
        if abs(_num(body, *path.split(".")) - expected) > slack:
            report.add(path, f"{_num(body, *path.split('.')):,.0f} where its parts give {expected:,.0f}")

    for path, source in _SAME_FIGURE:
        if path.split(".")[0] in body:
            check(path, _num(body, *source.split(".")))
    if s := body.get("ScheduleS"):
        check("ScheduleS.TotalGrossSalary", sum(_num(r, "Salarys", "GrossSalary") for r in s.get("Salaries") or []))
        check("ScheduleS.TotIncUnderHeadSalaries",
              max(0.0, _num(s, "TotalGrossSalary") - _num(s, "AllwncExtentExemptUs10") - _num(s, "DeductionUS16")))
    periods = ((body.get("ScheduleOS") or {}).get("DividendIncUs115BBDA") or {}).get("DateRange") or {}
    if any(periods.values()):
        dividends = _num(body, "ScheduleOS", "IncOthThanOwnRaceHorse", "DividendGross")
        if sum(periods.values()) != dividends:
            report.add("ScheduleOS.DividendIncUs115BBDA", f"periods add up to {sum(periods.values()):,.0f}, not {dividends:,.0f}")
    # Rules 168-172, 577 and 578: table F of Schedule CG against Schedule BFLA
    table = (body.get("ScheduleCGFor23") or {}).get("AccruOrRecOfCG") or {}
    for cell, head in (("ShortTermUnder20Per", "STCG20Per"), ("ShortTermUnderAppRate", "STCGAppRate"),
                       ("LongTermUnder12_5Per", "LTCG12_5Per")):
        split = ((table.get(cell) or {}).get("DateRange") or {}).values()
        if any(split):
            left = _num(body, "ScheduleBFLA", head, "IncBFLA", "IncOfCurYrAfterSetOffBFLosses")
            if sum(split) != left:
                report.add(f"ScheduleCGFor23.AccruOrRecOfCG.{cell}", f"periods add up to {sum(split):,.0f}, not {left:,.0f}")
    ti = body["PartB-TI"]
    # Total income is rounded to the nearest ten rupees (s.288A).
    check("PartB-TI.TotalIncome",
          max(0.0, _num(ti, "GrossTotalIncome") - _num(ti, "DeductionsUnderScheduleVIA")), slack=5)
    paid = _num(body, "PartB_TTI", "TaxPaid", "TaxesPaid", "TotalTaxesPaid")
    parts = sum(_num(body, "PartB_TTI", "TaxPaid", "TaxesPaid", c)
                for c in ("AdvanceTax", "TDS", "TCS", "SelfAssessmentTax"))
    if paid != parts:
        report.add("PartB_TTI.TaxPaid.TaxesPaid.TotalTaxesPaid", f"{paid:,.0f} where its parts give {parts:,.0f}")


def _audit_itemisation(body: dict, report: ValidationReport) -> None:
    """A schedule must not carry a total without its itemised rows."""
    for schedule_name, total_key, row_keys in _ITEMISED:
        schedule = body.get(schedule_name)
        if not isinstance(schedule, dict):
            continue
        total = _num(schedule, total_key)
        if total and not any(schedule.get(k) for k in row_keys):
            report.add(
                f"{schedule_name}.{total_key}",
                f"total {total:g} but no itemised rows ({', '.join(row_keys)})",
            )

    cg = body.get("ScheduleCGFor23")
    if isinstance(cg, dict) and _num(cg, "SumOfCGIncm"):
        for sub, row_keys in _CG_ROW_CONTAINERS:
            if any(cg.get(sub, {}).get(k) for k in row_keys):
                return
        report.add(
            "ScheduleCGFor23.SumOfCGIncm",
            f"total {_num(cg, 'SumOfCGIncm'):g} but no itemised capital-gain rows",
        )


def _check_cg_112a_tie(body: dict, report: ValidationReport) -> None:
    """Rule 134: CG B3a must equal the Schedule 112A column-14 total."""
    s112a = body.get("Schedule112A")
    if not isinstance(s112a, dict):
        return
    b3a = _num(body, "ScheduleCGFor23", "LongTermCapGain23", "SaleOfEquityShareUs112A", "BalanceCG")
    total = _num(s112a, "TotalBalance112A") or _num(s112a, "Balance112A")
    if b3a != total:
        report.add(
            "ScheduleCGFor23.LongTermCapGain23.SaleOfEquityShareUs112A.BalanceCG",
            f"CG B3a {b3a:g} does not tie to Schedule 112A total {total:g} (rule 134)",
        )


def _check_cfl_bfla_tie(body: dict, report: ValidationReport) -> None:
    """Rules 234/235: the b/f loss set off in CFL must tie to Schedule BFLA.

    ``ScheduleCFL.AdjTotBFLossInBFLA`` is the adjusted brought-forward loss that
    Schedule BFLA actually sets off; ``ScheduleBFLA.TotalBFLossSetOff`` totals the
    same figure. (The opening pool, ``TotalOfBFLossesEarlierYrs``, is compared
    only when the adjusted node is absent.)
    """
    cfl = body.get("ScheduleCFL")
    if not isinstance(cfl, dict):
        return
    adjusted = cfl.get("AdjTotBFLossInBFLA")
    cfl_bf = _sum_losses(adjusted) if isinstance(adjusted, dict) else _sum_losses(
        cfl.get("TotalOfBFLossesEarlierYrs")
    )
    bfla = body.get("ScheduleBFLA")
    bfla_setoff = (
        _num(bfla, "TotalBFLossSetOff", "TotBFLossSetoff")
        if isinstance(bfla, dict) else 0.0
    )
    if cfl_bf != bfla_setoff:
        report.add(
            "ScheduleCFL.AdjTotBFLossInBFLA",
            f"brought-forward loss set off {cfl_bf:g} does not tie to Schedule BFLA "
            f"set-off {bfla_setoff:g} (rules 234/235)",
        )


def _sum_losses(node: Any) -> float:
    detail = node.get("LossSummaryDetail") if isinstance(node, dict) else None
    if not isinstance(detail, dict):
        return 0.0
    return sum(float(v or 0) for v in detail.values())


def _check_schedule_fa(body: dict, report: ValidationReport) -> None:
    """Rule 746: Schedule FA is required when any asset is held outside India."""
    flag_value = (body.get("PartB_TTI") or {}).get("AssetOutIndiaFlag")
    if flag_value == "YES" and "ScheduleFA" not in body:
        report.add("PartB_TTI.AssetOutIndiaFlag", "AssetOutIndiaFlag=YES but ScheduleFA is absent")
    if flag_value != "YES" and ("ScheduleFA" in body or "ScheduleFSI" in body):
        report.add("PartB_TTI.AssetOutIndiaFlag",
                   "foreign assets or income are reported but AssetOutIndiaFlag is not YES")
