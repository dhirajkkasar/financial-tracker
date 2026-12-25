"""The return's figures beside the department's, and what was decided about each difference."""
from __future__ import annotations

from app.engine.itr.prefill import CELLS, usable_losses
from app.schemas.itr_models import ReturnInput, SettledIn

LABELS = {
    "salary": "Salary", "savings_interest": "Savings interest", "deposit_interest": "Deposit interest",
    "other_interest": "Other interest", "refund_interest": "Interest on a tax refund", "dividends": "Dividends",
    "tds_salary": "Tax deducted by employers", "tds_others": "Tax deducted by others", "tax_paid": "Tax paid by you",
    "stcl": "Short-term losses brought forward", "ltcl": "Long-term losses brought forward",
}
LOSSES = ("stcl", "ltcl")


def compare(inp: ReturnInput, *, deposits: float, bonds: float, losses: dict[str, float]) -> list[dict]:
    """One row per figure either side has. ``losses`` are the tracker's own, before any choice."""
    if inp.prefill is None:
        return []
    p, oi = inp.prefill, inp.other_income
    theirs_lost = {k: sum(x.amount for x in usable_losses(p, inp.ay_label) if x.loss_type == k.upper()) for k in LOSSES}
    figures = {
        "salary": (sum(f.gross_salary for f in inp.salary), sum(f.gross_salary for f in p.salary)),
        "savings_interest": (oi.savings_interest, p.savings_interest),
        "deposit_interest": (deposits, p.deposit_interest),
        "other_interest": (oi.other_interest + bonds, p.other_interest),
        "refund_interest": (oi.interest_on_it_refund, p.refund_interest),
        "dividends": (oi.dividends, p.dividends),
        "tds_salary": (sum(f.tds for f in inp.salary), sum(f.tds for f in p.salary)),
        "tds_others": (sum(t.tds for t in inp.tds_credits), sum(t.tds for t in p.tds)),
        "tax_paid": (sum(c.amount for c in inp.challans), sum(c.amount for c in p.challans)),
        **{k: (losses[k], theirs_lost[k]) for k in LOSSES},
    }
    rows = []
    for key, (ours, theirs) in figures.items():
        if not ours and not theirs:
            continue
        used = theirs if key in LOSSES and uses_theirs(inp, key) else ours
        settled = inp.settled.get(key)
        decided = bool(settled) and _same(settled.ours, used) and _same(settled.theirs, theirs)
        rows.append({
            "key": key, "label": LABELS[key], "ours": ours, "theirs": theirs, "used": used, "difference": used - theirs,
            "open": not _same(used, theirs) and not decided, "reason": settled.reason if decided else "",
            "can_type": key in CELLS,
            # Gold bond interest comes from the tracker, so the return cannot go below it
            "can_take": key != "other_interest" or theirs >= bonds,
            "note": f"Includes Rs {bonds:,.0f} of gold bond interest from the tracker" if key == "other_interest" and bonds else "",
        })
    return rows


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 1          # the department rounds to whole rupees


def uses_theirs(inp: ReturnInput, key: str) -> bool:
    """Losses start from the department's figure, when its file states any."""
    return inp.prefill is not None and inp.prefill.has_losses and key not in inp.own_losses


def settle(inp: ReturnInput, row: dict, use: str, amount: float | None, reason: str, bonds: float) -> None:
    """Record a decision. Taking a figure writes it into the return, so there is only ever one."""
    key, reason = row["key"], reason.strip()
    if use == "typed":
        if not row["can_type"]:
            raise ValueError(f"{row['label']}: change it in the return itself; it has more parts than one amount")
        if amount is None or amount < 0:
            raise ValueError("Enter an amount")
        if not reason:
            raise ValueError("Say why the amount differs from the department's")
    if key == "other_interest" and use != "ours" and (row["theirs"] if use == "theirs" else amount) < bonds:
        raise ValueError(f"The tracker has Rs {bonds:,.0f} of gold bond interest, which has to be declared")
    if key in LOSSES:
        inp.own_losses = [k for k in inp.own_losses if k != key] + ([key] if use == "ours" else [])
        used = row["ours"] if use == "ours" else row["theirs"]
    elif use == "ours":
        used = row["ours"]
    elif key in CELLS:
        used = row["theirs"] if use == "theirs" else amount
        # Gold bond interest is added from the tracker, so it is not part of the typed cell
        setattr(inp.other_income, CELLS[key], max(0.0, used - (bonds if key == "other_interest" else 0.0)))
    else:
        used = row["theirs"]
        _take_theirs(inp, key)
    inp.settled[key] = SettledIn(ours=used, theirs=row["theirs"], reason=reason)


def _take_theirs(inp: ReturnInput, key: str) -> None:
    p = inp.prefill
    if key == "tds_others":
        inp.tds_credits = [t.model_copy() for t in p.tds]
    elif key == "tax_paid":
        inp.challans = [c.model_copy() for c in p.challans]
    else:
        theirs = {f.employer_tan: f for f in p.salary}
        cells = ("tds",) if key == "tds_salary" else ("gross_salary", "perquisites", "profits_in_lieu")
        for f in inp.salary:
            for cell in cells:
                setattr(f, cell, getattr(theirs[f.employer_tan], cell) if f.employer_tan in theirs else 0.0)
        ours = {f.employer_tan for f in inp.salary}
        inp.salary += [f.model_copy() for tan, f in theirs.items() if tan not in ours]
