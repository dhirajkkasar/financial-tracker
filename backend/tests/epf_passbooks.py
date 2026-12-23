"""Made-up EPFO passbooks, line for line as the text of a real one comes out of the PDF (layout of 2026)."""
from tests.inbox_fakes import pdf

MEMBER = "BGBNG00000000000000001"
_MONTHS = ["Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb"]


def rupees(n):
    return f"{n:,}"


def passbook(year, opening, rows, interest=(0, 0, 0), closing=None, unlisted=0, total=None, middle=()):
    """`rows`: (employee, employer, pension) for each due month from April. `unlisted`: taken from the employee balance, on no line."""
    sums = [sum(r[i] for r in rows) for i in range(3)]
    if closing is None:
        closing = [opening[i] + sums[i] + interest[i] - (unlisted if i == 0 else 0) for i in range(3)]
    lines = ["Member Passbook", "Employees' Provident Fund Organisation", "BGBNG0000000000 / ACME TEST (INDIA) PRIVATE",
             "| Establishment ID/Name", "LIMITED", f"| Member ID/Name {MEMBER} / ASHA TESTER",
             f"EPF Passbook [ Financial Year - {year}-{year + 1} ]",
             f"OB Int. Updated upto 31/03/{year} " + " ".join(map(rupees, opening))]
    for i, row in enumerate(rows):
        due_month, due_year = (i + 3) % 12 + 1, year + (i + 3) // 12
        wage_year = year if i < 10 else year + 1
        lines += ["Cont. for the Due-Month",
                  f"{_MONTHS[i]}-{wage_year} 01-{due_month:02d}-{due_year} CR 2,00,000 15,000 " + " ".join(map(rupees, row)),
                  f"{due_year}{due_month:02d}"]
    lines += [*middle, f"Total Contributions for the year [ {year} ] " + " ".join(map(rupees, total or sums)),
              f"Total Transfer-Ins/VDRs for the year [ {year} ] 0 0 0", f"Total Withdrawals for the year [ {year} ] 0 0 0",
              f"Int. Updated upto 31/03/{year + 1} " + " ".join(map(rupees, interest)),
              f"Closing Balance as on 31/03/{year + 1} " + " ".join(map(rupees, closing)),
              "End Of Statement Printed On : 01-01-2027 10:00:00"]
    return pdf(*lines)
