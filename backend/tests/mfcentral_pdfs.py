"""Made-up MF Central consolidated statements with the layout of the real ones."""
from fpdf import FPDF

ALPHA = ("INF000A01011", "ABCDG-Alpha Growth Fund - Direct Plan", "Alpha Growth Fund - Direct Plan")
BETA = ("INF000B01019", "ZZ1-Beta Liquid Fund - Direct Plan - IDCW", "Beta Liquid Fund - Direct Plan - IDCW")


def fund(scheme, opening, rows, closing, folio="1234567", held=None):
    """A row is (date, words, amount, units)."""
    return {"scheme": scheme, "opening": opening, "rows": rows, "closing": closing, "folio": folio,
            "held": closing if held is None else held}


def mfcentral(*funds, start="01-Oct-2026", end="31-Oct-2026", pan="ABCDE1234F", half_yearly=False, xirr=False, idle=(), extra_total=0.0):
    """Half-yearly statements list the holdings only, one kind with a column each. Idle funds are held without transactions."""
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=6)

    def line(text):
        doc.cell(text=text, new_x="LMARGIN", new_y="NEXT")

    line("Half Yearly Consolidated Account Statement" if half_yearly else "Mutual Fund Consolidated Account Statement")
    line(f"Financial Transactions during the period {start} to {end}")
    line("Asha Tester")
    line(f"Summary of Holdings as on {end}")
    held = [f for f in (*funds, *idle) if float(f["held"].replace(",", ""))]
    head = (["Folio No", "ISIN", "Scheme Name", "Unit Balance", "Latest NAV", "Value", "Cost", " ", "XIRR%"] if xirr else
            ["Folio No", "ISIN", "Scheme Code -Scheme Name", "ARN Code", "Unit Balance", "NAV", "Cost Value", "Market Value", "TER"]
            if half_yearly else ["Folio No", "ISIN", "Scheme Code -Scheme Name", "Unit Balance", "NAV", "Cost Value", "Gain", "Market Value"])
    total = 0.0
    with doc.table(first_row_as_headings=False, line_height=3) as t:
        row = t.row()
        for c in head:
            row.cell(c)
        for f in held:
            units = float(f["held"].replace(",", ""))
            total += units * 10
            code, name = f["scheme"][1].split("-", 1)
            first, rest = f"{code}-{name[:12]}", name[12:]
            numbers = (f"ARN-DIRECT {units:,.3f} 10.0000 1,000.00 {units * 10:,.2f} 0.11" if half_yearly
                       else f"{units:,.3f} 10.0000 1,000.00 0.55% {units * 10:,.2f}")
            if xirr:
                row = t.row()
                for c in (f["folio"], f["scheme"][0], f"{first}\n{rest}", f"{units:,.3f}", "10.0000", f"{units * 10:,.2f}", "1,000.00", " ", "0.00%"):
                    row.cell(c)
            else:
                t.row().cell(f"{f['folio']} {f['scheme'][0]} {first} {numbers}\n{rest}", colspan=len(head))
        t.row().cell(f"Portfolio Value {total + extra_total:,.2f}", colspan=len(head))
    doc.ln(4)
    if not half_yearly:
        line("Transaction Details")
        for f in funds:
            line(f"{f['scheme'][2]} ISIN :{f['scheme'][0]}")
            line(f"Folio No. : {f['folio']}")
            with doc.table(first_row_as_headings=False, line_height=3) as t:
                for r in (["Holder", "Name", "PAN", "KYC Status/KIN", "Nominee"], ["Primary Holder", "ASHA TESTER", pan, "KYC OK", "Registered"]):
                    row = t.row()
                    for c in r:
                        row.cell(c)
            doc.ln(2)
            with doc.table(first_row_as_headings=False, line_height=3) as t:
                for r in (["Date", "Transaction", "Amount (Rs)", "NAV (Rs)", "Price (Rs)", "Units"], ["", "Opening Balance", "", "", "", f["opening"]],
                          *([day, words, amount, "10.0000", "10.0000", units] for day, words, amount, units in f["rows"]),
                          ["", "Closing Balance", "", "", "", f["closing"]]):
                    row = t.row()
                    for c in r:
                        row.cell(c or " ")
            doc.ln(4)
    return bytes(doc.output())
