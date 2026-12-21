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


def hdfc(account="50300000000001", principal="2,50,000.00", start="09 Dec 2026", period="24 Month(s)1 Day(s)", rate="6.5500",
         end="10 Dec 2028", maturity="2,84,746.00", kind="REINVEST. DEPOSIT", pan="ABCDE1234F", password=None):
    return pdf(
        "DEPOSIT CONFIRMATION/RENEWAL ADVICE", f"MS. ASHA MIDDLE TESTER Deposit Account {account}", "1, SOME HOUSE",
        "Cust ID of 1st Applicant 30000001", "Deposit Branch Name TOWN", f"Deposit Type {kind}", "Joint 1 :", "New Deposit", "Joint 2 :",
        "INITIAL DEPOSIT", f"PAN {pan}", "Deposit Deposit Rate of Interest Maturity Maturity +", "Period of Deposit",
        "Amount Start Date (% p.a.) Date Amount(in Rs.)", f"{principal} {start} {period} {rate} {end} {maturity}",
        "Deposit Amount (in word) SOME LAKH ONLY", "Nominee Ravi Tester", "Interest Payment Frequency ON MATURITY",
        "HDFC Bank computes interest on the fixed deposit", password=password)


def hdfc_branch(name="ASHARAVITESTER", maturity="110102.00"):
    """The bank's other layout, which comes out without spaces."""
    return pdf(
        "DEPOSITCONFIRMATION/RENEWALADVICE", "TypeofDeposit Resident", "DepositAccountNumber 50300000000002",
        f"NameandHoldingpattern {name}", "Currency INDIANRUPEES",
        "Current*PrincipalAmount DepositStartDate PeriodofDeposit RateofInterest(%p.a.) DepositMaturityDate Current*MaturityAmount",
        f"100000.00 09may2026 18months0days 6.45 09Nov2027 {maturity}", "Nomination :RAVITESTER")
