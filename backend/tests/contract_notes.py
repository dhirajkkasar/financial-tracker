"""Made-up contract notes with the layout of the real ones."""
from fpdf import FPDF

_TRADES = ["Order No.", "Order Time", "Trade No.", "Trade Time", "Security / Contract Description", "Buy(B) / Sell(S)", "Exchange",
           "Quantity", "Brokerage", "Net Rate per Unit", "Closing Rate per Unit (only for Derivatives)", "Net Total (Before Levies)", "Remarks"]
_SIDE = ["Quantity", "WAP (Weighted Average Price) (across exchanges)1", "Brokerage per Share", "WAP (across exchanges) after brokerage"]
_SUMMARY = ["ISIN", "Security Name / Symbol", *_SIDE, "Total Buy Value after Brokerage", *_SIDE, "Total Sell Value after Brokerage",
            "Net Quantity", "Net Obligation for ISIN"]


def trade(number, symbol, isin, side, units, price, brokerage=0.0, remarks="", exchange="NSE"):
    return dict(number=number, symbol=symbol, isin=isin, side=side, units=units, price=price, brokerage=brokerage, remarks=remarks,
                exchange=exchange)


def _table(doc, rows):
    with doc.table(line_height=4) as table:
        for row in rows:
            cells = table.row()
            for value in row:
                cells.cell(value)
    doc.ln(4)


def _summary(trades):
    rows = {}
    for t in trades:
        if t["isin"]:
            rows.setdefault((t["isin"], t["symbol"]), {"B": [0, 0.0], "S": [0, 0.0]})[t["side"]][0] += t["units"]
            rows[(t["isin"], t["symbol"])][t["side"]][1] += t["units"] * t["price"]
    for (isin, symbol), sides in rows.items():
        cells = [isin, symbol]
        for units, value in (sides["B"], sides["S"]):
            wap = f"{value / units if units else 0:.4f}"
            cells += [str(units), wap, "0.0000", wap, f"{value:.2f}"]
        yield [*cells, str(sides["B"][0] - sides["S"][0]), f"{sides['S'][1] - sides['B'][1]:.2f}"]


def note(*trades, day="22/12/2026", pan="ABCDE1234F", broker="Zerodha Broking Limited", summary_of=None, per_page=100, password=None):
    """`summary_of` makes the summary disagree; `per_page` breaks the list of trades over pages, without a new heading."""
    doc = FPDF(orientation="L", format="A3")
    doc.set_font("Helvetica", size=6)

    def lines(*texts):
        for text in texts:
            doc.cell(text=text, new_x="LMARGIN", new_y="NEXT")

    doc.add_page()
    lines("CONTRACT NOTE CUM TAX INVOICE", broker, "Contract Note No: CNT-26/27-1", f"Trade Date: {day} Settlement No: 1", "ASHA TESTER", f"PAN: {pan}")
    doc.add_page()
    lines("Equity")
    summary = list(_summary(trades if summary_of is None else summary_of))
    _table(doc, [["Security Description", "", "Buy", "", "", "", "", "Sell", "", "", "", "", "Net Obligation for ISIN", ""], _SUMMARY, *summary])
    lines("PAN of Trading Member ZZZZZ9999Z")
    rows = [["1100000000000001", "11:08:46", t["number"], "11:53:32", f"{t['symbol']}-EQ/{t['isin']}" if t["isin"] else t["symbol"], t["side"],
             t["exchange"], str(t["units"]), f"{t['brokerage']:.4f}", f"{t['price']:.2f}", "",
             f"({t['units'] * t['price']:.2f})" if t["side"] == "B" else f"{t['units'] * t['price']:.2f}", t["remarks"]] for t in trades]
    for i in range(0, max(len(rows), 1), per_page):
        doc.add_page()
        if i == 0:
            lines("Annexure A", "Equity")
        _table(doc, ([_TRADES] if i == 0 else []) + rows[i:i + per_page])
    if password:
        doc.set_encryption(owner_password="owner", user_password=password)
    return bytes(doc.output())
