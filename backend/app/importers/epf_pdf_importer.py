"""
EPF PDF parser for EPFO Member Passbook PDFs.

Parses ONLY page 1 of each passbook (page 2 contains taxable-data breakdowns
with different interest splits — using it would create duplicate/wrong transactions).

Transaction types produced (all on the single EPF asset, identified by member_id):
  - CONTRIBUTION (notes="Employee Share")          → employee EPF contributions
  - CONTRIBUTION (notes="Employer Share")          → employer EPF contributions
  - CONTRIBUTION (notes="Pension Contribution (EPS)") → EPS/pension contributions
  - CONTRIBUTION (notes="Transfer In - Employee Share")  → transfer-in from old employer
  - CONTRIBUTION (notes="Transfer In - Employer Share")  → transfer-in from old employer
  - INTEREST     (notes="Employee Interest")       → annual interest on employee account
  - INTEREST     (notes="Employer Interest")       → annual interest on employer account
  - INTEREST     (notes="EPS Interest")            → annual interest on EPS (usually 0)
  - INTEREST     (notes="TDS Deduction")           → TDS deducted from employee interest
  - TRANSFER     (notes="Claim: Against PARA 57(1)") → EPF withdrawal

Rows are checked against the printed totals and closing balance (_check_against_totals): what they do not explain
is a warning, except a small shortfall on the employee side, which is TDS that EPFO deducted without listing it.

Interest rows: produced only when "Int. Updated upto DD/MM/YYYY" is present on page 1.
  If EPS interest is 0, it is still recorded (for data completeness).
  If the interest row is absent (shows "Interest details N/A"), no interest txns are created.

txn_id strategy (SHA-256 based, stable across re-imports):
  - Employee contribution:    SHA256(member_id|CONTRIB_EMP|MMYYYY|emp_paise)
  - Employer contribution:    SHA256(member_id|CONTRIB_ER|MMYYYY|er_paise)
  - Pension contribution:     SHA256(member_id|CONTRIB_EPS|MMYYYY|eps_paise)
  - Transfer-in employee:     SHA256(member_id|TRANSFER_IN_EMP|DD-MM-YYYY|emp_paise)
  - Transfer-in employer:     SHA256(member_id|TRANSFER_IN_ER|DD-MM-YYYY|er_paise)
  - Employee interest:        SHA256(member_id|INTEREST_EMP|YYYY-MM-DD|emp_paise)
  - Employer interest:        SHA256(member_id|INTEREST_ER|YYYY-MM-DD|er_paise)
  - EPS interest:             SHA256(member_id|INTEREST_EPS|YYYY-MM-DD|eps_paise)
  - TDS deduction:            SHA256(member_id|TDS_EMP|YYYY-MM-DD|tds_paise)
  - Transfer/claim:           SHA256(member_id|TRANSFER|print_date|emp_paise|er_paise)
"""
import calendar
import hashlib
import io
import logging
import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Optional

import pdfplumber

from app.engine.ppf_epf_engine import is_pension
from app.importers.base import EPFClosing, ImportResult, ParsedTransaction, BaseImporter
from app.importers.helpers.pdf_password import LOCKED_PDF, is_locked
from app.importers.registry import register_importer

logger = logging.getLogger(__name__)

# Fixed sentinel used whenever a deterministic date is unavailable (print date
# missing and no interest date seen). Never use date.today() — txn_ids must be
# stable across re-imports.
_SENTINEL_DATE = date(1970, 1, 1)


def _sha256_id(prefix: str, *parts) -> str:
    raw = "|".join(str(p) for p in parts)
    return prefix + "_" + hashlib.sha256(raw.encode()).hexdigest()


def _parse_amount(s: str) -> Optional[float]:
    """Parse '1,234' or '-500' or '0' → float. Returns None on failure."""
    if s is None:
        return None
    cleaned = str(s).replace(",", "").strip()
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _amount_or_zero(value: Optional[float], errors: list[str], ctx: str) -> float:
    """Coerce a parsed amount to float, recording an error when unparseable."""
    if value is None:
        errors.append(f"Unparseable amount for {ctx}")
        return 0.0
    return value


def _last_day_of_month(mm: int, yyyy: int) -> date:
    last = calendar.monthrange(yyyy, mm)[1]
    return date(yyyy, mm, last)


def _parse_mmyyyy(mmyyyy: str) -> Optional[date]:
    """Parse 'MMYYYY' string → last day of that month."""
    mmyyyy = mmyyyy.strip()
    if len(mmyyyy) == 6:
        try:
            mm = int(mmyyyy[:2])
            yyyy = int(mmyyyy[2:])
            return _last_day_of_month(mm, yyyy)
        except (ValueError, IndexError):
            pass
    return None


# Since 2026 the description of a contribution wraps around its row, and its due month is YYYYMM:
#   Cont. for the Due-Month / Mar-2025 01-04-2025 CR 1,00,000 15,000 ... / 202504
_WRAPPED_START = re.compile(r"Cont\.\s+For\s+(?:the\s+)?Due-Month$", re.IGNORECASE)
_CREDIT_ROW = re.compile(r"([A-Za-z]{3}-\d{4}\s+\d{2}-\d{2}-\d{4}\s+CR)\s+([\d,\s]+)$")


def _join_wrapped(lines: list[str]) -> list[str]:
    """Each contribution on one line, with the due month as MMYYYY, as in the earlier layout."""
    lines = [line.strip() for line in lines]
    joined, i = [], 0
    while i < len(lines):
        row = _CREDIT_ROW.match(lines[i + 1]) if i + 2 < len(lines) and _WRAPPED_START.match(lines[i]) else None
        due = re.fullmatch(r"(\d{4})(\d{2})", lines[i + 2]) if row else None
        if due:
            joined.append(f"{row[1]} Cont. For Due-Month {due[2]}{due[1]} {row[2]}")
            i += 3
        else:
            joined.append(lines[i])
            i += 1
    return joined


_THREE_AMOUNTS = r".*?\s([\d,]+)\s+([\d,]+)\s+([\d,]+)$"
_PRINTED = {
    "opening": re.compile(r"OB\s+Int\.\s+Updated upto\b" + _THREE_AMOUNTS),
    "contributions": re.compile(r"Total\s+Contributions\b" + _THREE_AMOUNTS, re.IGNORECASE),
    "transfers": re.compile(r"Total\s+Transfer-Ins\b" + _THREE_AMOUNTS, re.IGNORECASE),
    "withdrawals": re.compile(r"Total\s+Withdrawals\b" + _THREE_AMOUNTS, re.IGNORECASE),
    "closing": re.compile(r"Closing Balance\b" + _THREE_AMOUNTS, re.IGNORECASE),
}
_COLUMNS = ("employee", "employer", "pension")
_TDS_MAX_RATE = 0.20            # s.206AA, without a valid PAN; otherwise 10%


def _printed_totals(lines: list[str]) -> dict[str, tuple[float, ...]]:
    found = {}
    for line in lines:
        for key, pattern in _PRINTED.items():
            if m := pattern.match(line):
                found[key] = tuple(_parse_amount(x) or 0.0 for x in m.groups())
    return found


def _column(notes: str) -> int:
    return 2 if is_pension(notes) else 1 if "Employer" in notes else 0


def _parse_ddmmyyyy(s: str) -> Optional[date]:
    """Parse 'DD/MM/YYYY' or 'DD-MM-YYYY'."""
    s = s.strip()
    m = re.match(r"(\d{2})[/\-](\d{2})[/\-](\d{4})", s)
    if m:
        day, mon, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(year, mon, day)
        except ValueError:
            pass
    return None


@dataclass
class EPFImportResult(ImportResult):
    """Extended ImportResult with EPF-specific metadata."""
    member_id: str = ""
    establishment_name: str = ""
    print_date: Optional[date] = None
    net_balance_inr: float = 0.0
    grand_total_emp_deposit: float = 0.0
    grand_total_er_deposit: float = 0.0


@register_importer
class EPFPDFImporter(BaseImporter):
    source = "epf"
    asset_type = "EPF"
    format = "pdf"

    """Parses EPFO Member Passbook PDFs (page 1 only)."""

    def __init__(self, **_kwargs):
        pass

    def parse(self, file_bytes: bytes, filename: str = "") -> EPFImportResult:
        result = EPFImportResult(source="epf_pdf")

        try:
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                if not pdf.pages:
                    result.errors.append("PDF has no pages")
                    return result
                # Only parse page 1 — page 2 contains taxable-breakdown data with
                # different interest splits that would create duplicate transactions.
                page1_text = pdf.pages[0].extract_text() or ""
                all_lines = _join_wrapped(page1_text.splitlines())

            # Extract metadata (also present on page 1)
            member_id = self._extract_member_id(all_lines)
            establishment_name = self._extract_establishment_name(all_lines)
            print_date = self._extract_print_date(all_lines)

            if not member_id:
                result.errors.append("Could not extract Member ID from PDF")
                return result

            result.member_id = member_id
            result.establishment_name = establishment_name or ""
            result.print_date = print_date

            transactions, grand_total_emp, grand_total_er, parse_errors = self._parse_transactions(
                all_lines, member_id, establishment_name or "", print_date
            )
            result.errors.extend(parse_errors)

            result.transactions = transactions
            result.grand_total_emp_deposit = grand_total_emp
            result.grand_total_er_deposit = grand_total_er
            self._check_against_totals(result, all_lines)
            result.net_balance_inr = 0.0  # EPF returns are computed from transactions

        except Exception as e:
            logger.warning("EPF PDF parsing error: %s", e)
            result.errors.append(LOCKED_PDF if is_locked(e) else f"Parse error: {e}")

        return result

    def _check_against_totals(self, result: EPFImportResult, lines: list[str]) -> None:
        """The rows read must explain the printed closing balance; what they do not is TDS or a warning."""
        printed = _printed_totals(lines)
        if "opening" not in printed or "closing" not in printed:
            result.warnings.append("The passbook shows no opening and closing balance to check its rows against.")
            return
        none = (0.0, 0.0, 0.0)
        sums = {"CONTRIBUTION": [0.0] * 3, "TRANSFER_IN": [0.0] * 3, "INTEREST": [0.0] * 3}
        for t in result.transactions:
            if t.txn_type in ("CONTRIBUTION", "INTEREST"):
                kind = "TRANSFER_IN" if t.notes.startswith("Transfer In") else t.txn_type
                sums[kind][_column(t.notes)] += -t.amount_inr if t.txn_type == "CONTRIBUTION" else t.amount_inr
        problems = [
            f"EPF {what}, {_COLUMNS[i]}: the rows add up to {sums[kind][i]:,.0f}, the passbook says {printed[key][i]:,.0f}."
            for kind, key, what in (("CONTRIBUTION", "contributions", "contributions"), ("TRANSFER_IN", "transfers", "transfers in"))
            if key in printed for i in range(3) if abs(sums[kind][i] - printed[key][i]) > 1
        ]
        withdrawn = printed.get("withdrawals", none)
        short = [printed["opening"][i] + sum(s[i] for s in sums.values()) - withdrawn[i] - printed["closing"][i] for i in range(3)]
        interest = [t for t in result.transactions if t.notes == "Employee Interest"]
        if not problems and any(abs(x) > 1 for x in short):
            if (len(interest) == 1 and abs(short[1]) <= 1 and abs(short[2]) <= 1 and not any(withdrawn)
                    and 1 < short[0] <= interest[0].amount_inr * _TDS_MAX_RATE
                    and not any(t.notes == "TDS Deduction" for t in result.transactions)):
                result.transactions.append(self._unlisted_tds(result.member_id, interest[0], short[0]))
                result.notes.append(
                    f"The employee balance is Rs {short[0]:,.0f} less than its rows add up to. Recorded as TDS on interest: "
                    "check it against Form 26AS.")
            else:
                problems = [f"EPF closing balance, {_COLUMNS[i]}: the rows lead to {printed['closing'][i] + short[i]:,.0f}, "
                            f"the passbook says {printed['closing'][i]:,.0f}." for i in range(3) if abs(short[i]) > 1]
        result.warnings.extend(problems)
        if result.transactions:
            result.epf_closing = EPFClosing(result.member_id, max(t.date for t in result.transactions),
                                            printed["closing"][0] + printed["closing"][1], printed["closing"][2],
                                            with_interest=bool(interest))

    @staticmethod
    def _unlisted_tds(member_id: str, interest: ParsedTransaction, amount: float) -> ParsedTransaction:
        # Same ID as a printed TDS row, should a later passbook list it.
        return replace(interest, amount_inr=-amount, notes="TDS Deduction",
                       txn_id=_sha256_id("epf", member_id, "TDS_EMP", interest.date.isoformat(), round(amount * 100), ""))

    def _extract_member_id(self, lines: list[str]) -> Optional[str]:
        """Extract member ID from 'Member ID/Name PYKRPXXX / NAME' line."""
        for line in lines:
            m = re.search(r"Member ID/Name\s+(\w+)\s*/", line)
            if m:
                return m.group(1).strip()
        return None

    def _extract_establishment_name(self, lines: list[str]) -> Optional[str]:
        """Extract establishment name from the passbook header.

        New format: the label line is "... | Establishment ID/Name" with the
        actual "CODE / NAME_PART1" on the previous line and NAME_PART2 on the next.
        Old format: everything on one line "Establishment ID/Name CODE / NAME".
        """
        for i, line in enumerate(lines):
            if "Establishment ID/Name" not in line:
                continue
            # Old format: label and value on same line
            m = re.search(r"Establishment ID/Name\s+\S+\s*/\s*(.+)", line)
            if m:
                return m.group(1).strip()
            # New format: value split across previous line (CODE / NAME_START) and next line (NAME_END)
            parts = []
            if i > 0:
                prev = lines[i - 1].strip()
                m = re.search(r"/\s*(.+)", prev)
                if m:
                    parts.append(m.group(1).strip())
            if i + 1 < len(lines):
                nxt = lines[i + 1].strip()
                _skip = re.search(r"Member|lnL;|UAN|Date of Birth|EPF Passbook|foÙkh", nxt)
                if nxt and not _skip:
                    parts.append(nxt)
            if parts:
                return " ".join(parts)
        return None

    def _extract_print_date(self, lines: list[str]) -> Optional[date]:
        """Extract print date from the passbook.

        Handles both formats:
          Old: '--fooj.k dh lekfIr-- eqfnzr 27-11-2018 17:27:26'
          New: '...eqfnzr/Printed On : 24-03-2026 15:07:02'
        """
        for line in lines:
            m = re.search(r"(?:eqfnzr|Printed On)[^0-9]*(\d{2}-\d{2}-\d{4})", line)
            if m:
                return _parse_ddmmyyyy(m.group(1))
        return None

    def _parse_transactions(
        self,
        lines: list[str],
        member_id: str,
        establishment_name: str,
        print_date: Optional[date],
    ) -> tuple[list[ParsedTransaction], float, float, list[str]]:
        """
        Parse all transaction rows from page 1 of the passbook.

        Returns (transactions, grand_total_emp_deposit, grand_total_er_deposit, errors).

        Interest rows produce 3 separate INTEREST transactions (employee, employer, EPS).
        Transfer-in rows (from old employer) produce CONTRIBUTION transactions.
        TDS deduction rows produce negative INTEREST transactions.
        """
        transactions = []
        errors: list[str] = []
        grand_total_emp = 0.0
        grand_total_er = 0.0
        # Sequence counters disambiguate repeated sentinel-dated rows so txn_ids
        # stay unique without resorting to date.today().
        sentinel_seq = 0

        # Track the last interest date for associating TDS deductions with a year
        last_interest_date: Optional[date] = None

        asset_name = f"EPF — {establishment_name}"

        for line in lines:
            line = line.strip()
            if not line:
                continue

            # --- Grand Total row (summary, skip) ---
            if re.match(r"Grand Total\b", line):
                gt_m = re.match(r"Grand Total\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)", line)
                if gt_m:
                    grand_total_emp = _amount_or_zero(_parse_amount(gt_m.group(1)), errors, "Grand Total employee deposit")
                    grand_total_er = _amount_or_zero(_parse_amount(gt_m.group(2)), errors, "Grand Total employer deposit")
                continue

            # --- Skip summary/total rows ---
            if re.match(r"Total\s+(Contributions|Transfer|Withdrawals)\b", line, re.IGNORECASE):
                continue

            # --- Contribution row ---
            # Format: "MonthName-YYYY DD-MM-YYYY CR Cont. For Due-Month MMYYYY emp_wages er_wages emp_epf er_epf eps"
            cont_m = re.search(
                r"Cont\.\s+For\s+(?:Due-Month\s+)?(\d{6})\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)",
                line,
            )
            if cont_m:
                mmyyyy = cont_m.group(1)
                # groups 2,3 are wages (emp/er) — skip; groups 4,5,6 are EPF emp, EPF er, EPS
                emp_amt = _amount_or_zero(_parse_amount(cont_m.group(4)), errors, f"contribution {mmyyyy} employee")
                er_amt = _amount_or_zero(_parse_amount(cont_m.group(5)), errors, f"contribution {mmyyyy} employer")
                eps_amt = _amount_or_zero(_parse_amount(cont_m.group(6)), errors, f"contribution {mmyyyy} EPS")
                txn_date = _parse_mmyyyy(mmyyyy)
                if txn_date is None:
                    continue

                if emp_amt == 0 and er_amt == 0 and eps_amt == 0:
                    continue

                if emp_amt > 0:
                    emp_paise = round(emp_amt * 100)
                    transactions.append(ParsedTransaction(
                        source="epf_pdf",
                        asset_name=asset_name,
                        asset_identifier=member_id,
                        asset_type="EPF",
                        txn_type="CONTRIBUTION",
                        date=txn_date,
                        amount_inr=-emp_amt,
                        txn_id=_sha256_id("epf", member_id, "CONTRIB_EMP", mmyyyy, emp_paise),
                        notes="Employee Share",
                    ))

                if er_amt > 0:
                    er_paise = round(er_amt * 100)
                    transactions.append(ParsedTransaction(
                        source="epf_pdf",
                        asset_name=asset_name,
                        asset_identifier=member_id,
                        asset_type="EPF",
                        txn_type="CONTRIBUTION",
                        date=txn_date,
                        amount_inr=-er_amt,
                        txn_id=_sha256_id("epf", member_id, "CONTRIB_ER", mmyyyy, er_paise),
                        notes="Employer Share",
                    ))

                if eps_amt > 0:
                    eps_paise = round(eps_amt * 100)
                    transactions.append(ParsedTransaction(
                        source="epf_pdf",
                        asset_name=asset_name,
                        asset_identifier=member_id,
                        asset_type="EPF",
                        txn_type="CONTRIBUTION",
                        date=txn_date,
                        amount_inr=-eps_amt,
                        txn_id=_sha256_id("epf", member_id, "CONTRIB_EPS", mmyyyy, eps_paise),
                        notes="Pension Contribution (EPS)",
                    ))
                continue

            # --- Interest row: "Int. Updated upto DD/MM/YYYY emp_int er_int eps_int" ---
            # Note: "OB Int. Updated upto ..." starts with "OB" and is the opening balance —
            # re.match anchors at start so it won't match that line.
            int_m = re.match(
                r"Int\.\s+Updated upto\s+(\d{2}/\d{2}/\d{4})\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)",
                line,
            )
            if int_m:
                int_date = _parse_ddmmyyyy(int_m.group(1))
                if int_date is None:
                    continue

                emp_int = _amount_or_zero(_parse_amount(int_m.group(2)), errors, f"interest {int_m.group(1)} employee")
                er_int = _amount_or_zero(_parse_amount(int_m.group(3)), errors, f"interest {int_m.group(1)} employer")
                eps_int = _amount_or_zero(_parse_amount(int_m.group(4)), errors, f"interest {int_m.group(1)} EPS")

                # Skip if all zero (interest not yet credited / N/A)
                if emp_int == 0 and er_int == 0 and eps_int == 0:
                    continue

                last_interest_date = int_date
                year_key = int_date.strftime("%Y-%m-%d")

                transactions.append(ParsedTransaction(
                    source="epf_pdf",
                    asset_name=asset_name,
                    asset_identifier=member_id,
                    asset_type="EPF",
                    txn_type="INTEREST",
                    date=int_date,
                    amount_inr=emp_int,
                    txn_id=_sha256_id("epf", member_id, "INTEREST_EMP", year_key, round(emp_int * 100)),
                    notes="Employee Interest",
                ))

                transactions.append(ParsedTransaction(
                    source="epf_pdf",
                    asset_name=asset_name,
                    asset_identifier=member_id,
                    asset_type="EPF",
                    txn_type="INTEREST",
                    date=int_date,
                    amount_inr=er_int,
                    txn_id=_sha256_id("epf", member_id, "INTEREST_ER", year_key, round(er_int * 100)),
                    notes="Employer Interest",
                ))

                # EPS interest: always record when interest row is present, even if 0
                transactions.append(ParsedTransaction(
                    source="epf_pdf",
                    asset_name=asset_name,
                    asset_identifier=member_id,
                    asset_type="EPF",
                    txn_type="INTEREST",
                    date=int_date,
                    amount_inr=eps_int,
                    txn_id=_sha256_id("epf", member_id, "INTEREST_EPS", year_key, round(eps_int * 100)),
                    notes="EPS Interest",
                ))
                continue

            # --- TDS deduction row ---
            # Format: "Deduction of TDS on int on EE Cont Amt above 2.5 L -500 0 0"
            # Only on page 1; appears after the interest row for that year.
            tds_m = re.match(r"Deduction of TDS\b.*?([-\d,]+)\s+([-\d,]+)\s+([-\d,]+)\s*$", line)
            if tds_m:
                emp_tds_raw = _parse_amount(tds_m.group(1))
                er_tds_raw = _parse_amount(tds_m.group(2))
                eps_tds_raw = _parse_amount(tds_m.group(3))
                if emp_tds_raw is None and er_tds_raw is None and eps_tds_raw is None:
                    errors.append(f"Unparseable TDS amounts for line: {line}")
                    continue
                emp_tds = emp_tds_raw if emp_tds_raw is not None else 0.0
                er_tds = er_tds_raw if er_tds_raw is not None else 0.0
                use_date = last_interest_date or print_date or _SENTINEL_DATE
                if use_date is _SENTINEL_DATE:
                    sentinel_seq += 1
                year_key = use_date.strftime("%Y-%m-%d")
                seq_suffix = f"|{sentinel_seq}" if use_date is _SENTINEL_DATE else ""

                if emp_tds != 0:
                    transactions.append(ParsedTransaction(
                        source="epf_pdf",
                        asset_name=asset_name,
                        asset_identifier=member_id,
                        asset_type="EPF",
                        txn_type="INTEREST",
                        date=use_date,
                        amount_inr=emp_tds,  # negative = reduces current value
                        txn_id=_sha256_id("epf", member_id, "TDS_EMP", year_key, round(abs(emp_tds) * 100), seq_suffix),
                        notes="TDS Deduction",
                    ))
                if er_tds != 0:
                    transactions.append(ParsedTransaction(
                        source="epf_pdf",
                        asset_name=asset_name,
                        asset_identifier=member_id,
                        asset_type="EPF",
                        txn_type="INTEREST",
                        date=use_date,
                        amount_inr=er_tds,
                        txn_id=_sha256_id("epf", member_id, "TDS_ER", year_key, round(abs(er_tds) * 100), seq_suffix),
                        notes="TDS Deduction",
                    ))
                continue

            # --- Transfer/Claim withdrawal row: "Claim: Against PARA 57(1) emp_wd er_wd" ---
            claim_m = re.match(r"Claim:\s+Against PARA 57\(1\)\s+([\d,]+)\s+([\d,]+)", line)
            if claim_m:
                emp_wd_raw = _parse_amount(claim_m.group(1))
                er_wd_raw = _parse_amount(claim_m.group(2))
                if emp_wd_raw is None and er_wd_raw is None:
                    errors.append(f"Unparseable claim amounts for line: {line}")
                    continue
                emp_wd = emp_wd_raw if emp_wd_raw is not None else 0.0
                er_wd = er_wd_raw if er_wd_raw is not None else 0.0
                total_wd = emp_wd + er_wd
                use_date = print_date or _SENTINEL_DATE
                if use_date is _SENTINEL_DATE:
                    sentinel_seq += 1
                    seq_suffix = f"|{sentinel_seq}"
                else:
                    seq_suffix = ""
                emp_paise = round(emp_wd * 100)
                er_paise = round(er_wd * 100)
                txn_id = _sha256_id(
                    "epf", member_id, "TRANSFER", use_date.isoformat(), emp_paise, er_paise, seq_suffix
                )
                transactions.append(ParsedTransaction(
                    source="epf_pdf",
                    asset_name=asset_name,
                    asset_identifier=member_id,
                    asset_type="EPF",
                    txn_type="TRANSFER",
                    date=use_date,
                    amount_inr=total_wd,  # positive = inflow (withdrawal from EPF to member)
                    txn_id=txn_id,
                    notes="Claim: Against PARA 57(1)",
                ))
                continue

            # --- Transfer-in row (from old employer) ---
            # Format: "Month-YYYY DD-MM-YYYY CR [description] emp_wages er_wages emp_epf er_epf eps"
            # These are CR rows that do NOT contain "Cont. For".
            # We extract the last 5 number tokens as [emp_wages, er_wages, emp_epf, er_epf, eps].
            cr_m = re.match(r"[A-Za-z]{3}-\d{4}\s+(\d{2}-\d{2}-\d{4})\s+CR\b", line)
            if cr_m and "cont. for" not in line.lower():
                txn_date = _parse_ddmmyyyy(cr_m.group(1))
                if txn_date is None:
                    continue

                tokens = re.findall(r"[\d,]+", line)
                if len(tokens) < 5:
                    continue  # not enough numbers (e.g. a label-only CR line)

                last5 = tokens[-5:]
                emp_epf_raw = _parse_amount(last5[2])
                er_epf_raw = _parse_amount(last5[3])
                eps_epf_raw = _parse_amount(last5[4])
                if emp_epf_raw is None and er_epf_raw is None and eps_epf_raw is None:
                    errors.append(f"Unparseable transfer-in amounts for line: {line}")
                    continue
                emp_epf = emp_epf_raw if emp_epf_raw is not None else 0.0
                er_epf = er_epf_raw if er_epf_raw is not None else 0.0
                eps_epf = eps_epf_raw if eps_epf_raw is not None else 0.0

                if emp_epf == 0 and er_epf == 0 and eps_epf == 0:
                    continue

                date_key = txn_date.isoformat()

                if emp_epf > 0:
                    emp_paise = round(emp_epf * 100)
                    transactions.append(ParsedTransaction(
                        source="epf_pdf",
                        asset_name=asset_name,
                        asset_identifier=member_id,
                        asset_type="EPF",
                        txn_type="CONTRIBUTION",
                        date=txn_date,
                        amount_inr=-emp_epf,
                        txn_id=_sha256_id("epf", member_id, "TRANSFER_IN_EMP", date_key, emp_paise),
                        notes="Transfer In - Employee Share",
                    ))

                if er_epf > 0:
                    er_paise = round(er_epf * 100)
                    transactions.append(ParsedTransaction(
                        source="epf_pdf",
                        asset_name=asset_name,
                        asset_identifier=member_id,
                        asset_type="EPF",
                        txn_type="CONTRIBUTION",
                        date=txn_date,
                        amount_inr=-er_epf,
                        txn_id=_sha256_id("epf", member_id, "TRANSFER_IN_ER", date_key, er_paise),
                        notes="Transfer In - Employer Share",
                    ))

                if eps_epf > 0:
                    eps_paise = round(eps_epf * 100)
                    transactions.append(ParsedTransaction(
                        source="epf_pdf",
                        asset_name=asset_name,
                        asset_identifier=member_id,
                        asset_type="EPF",
                        txn_type="CONTRIBUTION",
                        date=txn_date,
                        amount_inr=-eps_epf,
                        txn_id=_sha256_id("epf", member_id, "TRANSFER_IN_EPS", date_key, eps_paise),
                        notes="Transfer In - Pension (EPS)",
                    ))
                continue

        return transactions, grand_total_emp, grand_total_er, errors
