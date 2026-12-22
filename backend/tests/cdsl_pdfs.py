"""Made-up CDSL consolidated statements with the table layout of the real ones."""
from fpdf import FPDF

ALPHA, BETA = ("INF000A01011", "ABCDG - Alpha Growth Fund - Direct Plan"), ("INF000B01019", "ZZ1 - Beta Index Fund - Direct Plan")


def _table(doc, rows, widths):
    with doc.table(col_widths=widths, first_row_as_headings=False, line_height=3) as t:
        for r in rows:
            row = t.row()
            for c in r:
                row.cell(**c) if isinstance(c, dict) else row.cell(c or " ")
    doc.ln(4)


def fund(scheme, opening, rows, closing, folio="1234567/0", held=None):
    """A row is (date, words, amount, units) or (…, income, capital)."""
    return {"isin": scheme[0], "name": scheme[1], "opening": opening, "rows": rows, "closing": closing, "folio": folio, "held": held or closing}


def cdsl(*funds, demat=(), start="01-10-2026", end="31-10-2026", pan="ABCDE1234F", split=False, drop_total=False, idle=()):
    """split starts a new page after each fund's opening row; idle funds are held but had no transactions."""
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=6)

    def line(text):
        doc.cell(text=text, new_x="LMARGIN", new_y="NEXT")
    for text in ("CONSOLIDATED ACCOUNT STATEMENT (CAS) FOR SECURITIES HELD IN DEMAT", f"FORM AND INVESTMENTS IN MUTUAL FUNDS FOR THE PERIOD FROM {start}",
                 "(second language)", f"TO {end}", f"ASHA TESTER ( PAN :{pan} )", "CDSL Demat Accounts", "Nominee : RAVI"):
        line(text)
    nine = (12, 40, 15, 12, 12, 15, 10, 10, 10)
    if demat:
        _table(doc, [["ISIN", "Security", "Current Bal", "Frozen", "Pledge", "Pledge Setup", "Free Bal", "Price", "Value"],
                     *([isin, name, units, "--", "--", "--", units, "10.0000", f"{float(units) * 10:,.2f}"] for isin, name, units in demat),
                     [{"text": f"Portfolio Value ` {sum(float(d[2]) for d in demat) * 10:,.2f} as on {end}", "colspan": 9}]], (20, 40, 15, 10, 10, 15, 15, 15, 15))
    for f in funds:
        line(f["name"])
        body = [["", "Opening Balance", "", "", "", f["opening"], "", "", ""],
                *([day, words, amount, "10.0", "10.0", units, ".5", *(rest or ("0", "0"))] for day, words, amount, units, *rest in f["rows"]),
                ["", "Closing Balance", "", "", "", f["closing"], "", "", ""]]
        cut = 1 if split else len(body)
        _table(doc, [[{"text": f"ISIN : {f['isin']} UCC : X1", "colspan": 9}],
                     ["Date", "Transaction Description", "Amount", "NAV", "Price", "Units", "Stamp Duty", "Income", "Capital"], *body[:cut]], nine)
        if body[cut:]:
            doc.add_page()
            _table(doc, body[cut:], nine)
    held = [f for f in (*funds, *idle) if float(f["held"])]
    total = sum(float(f["held"]) * 10 for f in held) + (999 if drop_total else 0)
    if held:
        _table(doc, [["Scheme Name", "ISIN", "Folio No.", "Closing", "NAV", "Invested", "Valuation", "Profit", "%"],
                     *([f["name"], f["isin"], f["folio"], f["held"], "10.0", "1,000.00", f"{float(f['held']) * 10:,.2f}", "-1.00", "-0.1"] for f in held),
                     ["Grand Total", "", "", "", "", "1,000.00", f"{total:,.2f}", "", ""]], (40, 20, 18, 14, 10, 14, 14, 10, 8))
    return bytes(doc.output())
