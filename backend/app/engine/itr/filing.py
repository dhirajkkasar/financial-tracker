"""How a return is filed: on time, late, or in place of one already filed."""
from __future__ import annotations

import re
from datetime import date

from app.schemas.itr_models import ReturnInput

_SECTION = {"original": 11, "late": 12, "revised": 17}      # 139(1), 139(4), 139(5)


def _parse(day: str) -> date | None:
    try:
        return date.fromisoformat(day)
    except ValueError:
        return None


def cells(inp: ReturnInput) -> dict:
    """The forms' FilingStatus cells, alike in ITR-1 and ITR-2."""
    f = inp.filing
    out = {"ReturnFileSec": _SECTION[f.kind], "OptOutNewTaxRegime": "Y" if inp.regime == "old" else "N"}
    if f.kind == "revised":
        out |= {"ReceiptNo": f.receipt_no.strip(), "OrigRetFiledDate": f.filed_on}
    return out


def first_was_late(inp: ReturnInput, due: date | None) -> bool:
    if inp.filing.kind == "late":
        return True
    filed = _parse(inp.filing.filed_on)
    return bool(inp.filing.kind == "revised" and due and filed and filed > due)


def problems(inp: ReturnInput, due: date | None) -> list[str]:
    out, f = [], inp.filing
    if f.kind == "revised":
        filed = _parse(f.filed_on)
        if not re.fullmatch(r"\d{15}", f.receipt_no.strip()):
            out.append("Enter the 15-digit acknowledgement number of the first return")
        if filed is None or filed < date(int(inp.ay_label[:4]), 4, 1):
            out.append("Enter the date the first return was filed")
    if inp.regime == "old" and first_was_late(inp, due):
        out.append("A late return cannot use the old regime: choose the new one")       # s.115BAC(6)
    return out


def notes(inp: ReturnInput, due: date | None, today: date, first_regime: str | None = None) -> list[str]:
    out, kind = [], inp.filing.kind
    year_end = date(int(inp.ay_label[:4]), 12, 31)
    if due and kind == "original" and today > due:
        out.append(f"The due date, {due:%d %B %Y}, has passed. Under Documents choose a late return, "
                   "or a revised one if you filed before")
    if due and kind == "late" and today <= due:
        out.append(f"The due date, {due:%d %B %Y}, has not passed yet, so this return is not late")
    if kind == "late" and today > year_end:
        out.append(f"A late return could be filed until 31 December {year_end.year}")
    if kind == "revised" and today > year_end:
        out.append(f"A fee can apply to a return revised after 31 December {year_end.year}; the department's utility works it out")
    if kind == "revised" and first_regime and first_regime != inp.regime:
        out.append(f"The first return used the {first_regime} regime. Changing it in a revised return is generally accepted "
                   "without business income, but check it with a tax adviser first")
    return out
