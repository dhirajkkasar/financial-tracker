"""Made-up Paasa emails with the layout of the real ones."""
from email.message import EmailMessage

from tests.inbox_fakes import pdf


def order(side="BUY", ticker="VOO", name="Vanguard S&P 500 ETF", shares="1", avg="669.00", amount="669.00", fee="0.35",
          filled="11 Jun 2026 12:23 am", to="asha@home.example"):
    """An "order executed" email as Paasa sends it. The fill time is IST."""
    msg = EmailMessage()
    msg["Authentication-Results"] = "mx.google.com; dkim=pass header.i=@paasa.co header.s=resend"
    msg["From"], msg["To"], msg["Subject"] = "Paasa <orders@paasa.co>", to, f"{ticker} order executed"
    msg["Date"] = "Wed, 10 Jun 2026 18:53:46 +0000"
    msg.set_content(
        f"{side} {ticker}\n"
        f"Here's a summary of your recent {side.lower()} order for {name}:\n"
        "Order type Limit Order\n"
        f"Shares {shares}\n"
        f"Limit Price ${avg}\n"
        f"Average price ${avg}\n"
        f"{side.capitalize()} amount ${amount}\n"
        "Portfolio Direct Investing\n"
        "Submitted 10 Jun 2026\n"
        f"Filled at {filled}\n"
        f"Est. brokerage fee ${fee} Final brokerage is calculated and updated by Interactive Brokers at the end of day.\n"
        "Need help or have questions? Reach out to us.\n")
    msg.add_alternative(f"<html><body><p>{side} {ticker}</p></body></html>", subtype="html")
    return msg.as_bytes()


def snapshot(*holdings, start="12 December 2026", end="19 December 2026"):
    """The weekly snapshot PDF. A holding is (name, ticker, quantity)."""
    lines = ["Weekly snapshot", f"{start} - {end}", "Investor", "Name ASHA TESTER", "Overview",
             "Total portfolio (cash + investments) $943.24", "Direct Investing", "$811.92 -$59.08 (-6.78%) all time",
             "Name Current price Quantity Amount invested Total value Last week P/L All time P/L"]
    for name, ticker, quantity in holdings:
        lines += [f"{name} $670.700 +$22.27 +$1.70", f"{quantity} $669.000 $670.700", f"{ticker} $669.000 avg. (+3.43%) (+0.25%)"]
    return pdf(*lines, "For queries, contact us")
