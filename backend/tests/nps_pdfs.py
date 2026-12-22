"""Made-up NPS statements with the two table layouts of the real ones."""
from fpdf import FPDF

E1, C1 = "NPS TRUST- A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME E - TIER I POP", "SBI PENSION FUND SCHEME C - TIER I POP"
E2_POP = "NPS TRUST- A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME E - TIER II POP"
E2_DIRECT = E2_POP.replace("POP", "DIRECT")


def _document(name):
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=6)
    for line in ("NPS TRANSACTION STATEMENT", "NPS Transaction Statement for Tier I Account", f"Subscriber Name {name}", "Nominee RAVI"):
        doc.cell(text=line, new_x="LMARGIN", new_y="NEXT")
    return doc


def _table(doc, rows, widths):
    with doc.table(col_widths=widths, first_row_as_headings=False, line_height=3) as t:
        for r in rows:
            row = t.row()
            for c in r:
                row.cell(**c) if isinstance(c, dict) else row.cell(c)
    doc.ln(4)


def side_by_side(schemes, rows, charges=False, split_at=None, summary=None, name="MS ASHA TESTER"):
    """Until August 2026. A row is (date, words, [(amount, units, nav) per scheme]); split_at starts a new page there."""
    doc = _document(name)
    if summary:
        _table(doc, [["Particulars", "References", *schemes], ["Scheme wise Value", "E=U*N", *["1.00"] * len(schemes)],
                     ["Total Units", "U", *summary]], (20, 10, *[30] * len(schemes)))
    extra = [{"text": "Withdrawal/ deduction in units (Rs)", "rowspan": 3}] if charges else []
    head = [
        [{"text": "Date", "rowspan": 3}, {"text": "Particulars", "rowspan": 3}, *extra, *({"text": s, "colspan": 2} for s in schemes)],
        [c for _ in schemes for c in ("Amount (Rs)", {"text": "Units", "rowspan": 2})],
        ["NAV (Rs)" for _ in schemes],
    ]
    body = []
    for day, words, cells in rows:
        two = any(nav for _, _, nav in cells)
        span = {"rowspan": 2} if two else {}
        body.append([[{"text": day, **span}, {"text": words, **span}, *([{"text": "(33.63)" if "Billing" in words else " ", **span}] if charges else []),
                      *(c for amount, units, _ in cells for c in (amount or " ", {"text": units or " ", **span}))]]
                    + ([[nav or " " for _, _, nav in cells]] if two else []))
    widths = (12, 30, *([12] if charges else []), *[14] * 2 * len(schemes))
    cut = len(body) if split_at is None else split_at
    _table(doc, head + [line for r in body[:cut] for line in r], widths)
    if body[cut:]:
        doc.add_page()
        _table(doc, [line for r in body[cut:] for line in r], widths)
    return bytes(doc.output())


def one_by_one(*blocks, split=False, summary=None, name="MS ASHA TESTER"):
    """Since September 2026. A block is (scheme, [(date, words, amount, nav, units)]); split breaks each after its first row."""
    doc = _document(name)
    if summary:
        _table(doc, [["Particulars", "Scheme wise Value", "Total Units ( U )", "NAV ( N )"], *([s, "1.00", u, "1.0"] for s, u in summary)], (60, 20, 20, 20))
    for scheme, rows in blocks:
        rows = [[c or " " for c in r] for r in rows]
        cut = 1 if split else len(rows)
        _table(doc, [[{"text": scheme, "colspan": 5}], ["Date", "Description", "Amount", "NAV", "Units"], *rows[:cut]], (15, 50, 20, 20, 20))
        if rows[cut:]:
            doc.add_page()
            _table(doc, rows[cut:], (15, 50, 20, 20, 20))
    return bytes(doc.output())
