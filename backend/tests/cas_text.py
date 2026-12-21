"""Builds made-up CAS statement text in the layout pdfplumber extracts."""

HEADER = "Consolidated Account Statement\n01-Jan-2015 To 21-Dec-2026\n"


def fund(rows, *, scheme="ABCDG-Alpha Growth Fund - Direct Plan (Non-Demat) - ISIN: INF000A01011(Advisor: DIRECT) Registrar : CAMS",
         folio="1234567 / 0", pan="ABCDE1234F", opening="0.000", closing="0.000", nav="10.0000",
         nav_date="18-Dec-2026", value="0.00", cost="0.00"):
    return "\n".join([
        f"Folio No: {folio} PAN: {pan} KYC: OK PAN: OK", "ASHA TESTER", scheme,
        "Nominee 1: Nominee 2: Nominee 3:", f"Opening Unit Balance: {opening}", *rows,
        f"Closing Unit Balance: {closing} NAV on {nav_date}: INR {nav} Total Cost Value: {cost} "
        f"Market Value on {nav_date}: INR {value}", ""])


def statement(*funds):
    return HEADER + "\n".join(funds)
