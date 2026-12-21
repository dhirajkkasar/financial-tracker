"""Made-up FD advices with the layout of the real ones."""
from tests.inbox_fakes import pdf


def sbi(start="10/01/2025", end="08/01/2027", principal="100000.00", maturity="114394.00", rate="6.8", name="Miss. RAVI TESTER",
        account="00000012345678901", special=True, password=None):
    return pdf(
        "This is not a negotiable document", "STATE BANK OF INDIA", "( Multi Option Deposit )",
        f"e-{'Special ' if special else ''}Term Deposit Advice", "Date : 22-Feb-2025", "Name Customer Number", f"{name} 80000000001",
        "Debit Account Number : 00000099999999999 Mode of operation : Single",
        "Scheme : STD-MOD GENPUB IND-1YR- Nominee(s) : ASHA", "<2YRINR TESTER",
        "e-TDR/e-STDR Tenure Fixed Principal Amt Value/ Maturity Maturity", "Account No. Rate Renewal Date Value", "Interest Date", "@",
        f"{account} 1 Year(s) {rate}% INR {start} {end} INR", f"11 Month(s) {principal} {maturity}", "29 Day(s)",
        "Terms and Conditions for e-TDR / e-STDR", password=password)


def icici(name="M/S. ASHA MIDDLE TESTER HUF", plan="Cumulative Plan", maturity="606,812.00", account="500000000001", password=None):
    return pdf(
        "Fixed Deposit Advice", "Non-Transferable and Non-Negotiable", f"{name} Primary Customer ID : 500000009",
        f"1, SOME HOUSE Account No. : {account}", f"SOME ROAD Deposit Type : {plan}", "TOWN Date of Deposit : 08-03-2026",
        "TOWN - 400001 Value Date : 08-03-2026",
        "Principal Amount : ` 5,00,000.00 (Rupees Five Lakhs only) Rate of Interest : 6.5 % p.a.",
        f"Period : 36 Months 1 Days Maturity Amount* : ` {maturity}", "Auto Renewal : No Maturity Date : 09-03-2029",
        "Nominee Name : RAVI", "For T&Cs, visit www.icicibank.com. Sincerely, Team ICICI Bank", password=password)
