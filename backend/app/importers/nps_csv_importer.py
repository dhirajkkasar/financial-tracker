import csv
import hashlib
import io
import logging
import re
from datetime import datetime
from typing import Optional

from app.importers.base import BaseImporter, ClosingUnits, ImportResult, ParsedTransaction
from app.importers.registry import register_importer

logger = logging.getLogger(__name__)


@register_importer
class NPSImporter(BaseImporter):
    source = "nps"
    asset_type = "NPS"
    format = "csv"
    """Parses NPS transaction statement CSV (multi-section format)."""

    def __init__(self, **_kwargs):
        pass

    def parse(self, file_bytes: bytes, filename: str = "") -> ImportResult:
        result = ImportResult(source="nps")
        try:
            text = file_bytes.decode("utf-8-sig")
            lines = text.strip().split("\n")
            tier = self._detect_tier(lines)
            txn_section = self._find_transaction_section(lines)
            if txn_section is None:
                result.warnings.append("No 'Transaction Details' section found")
                return result
            schemes = self._parse_scheme_blocks(txn_section)
            for scheme_name, rows in schemes:
                self._read_scheme(scheme_name, rows, tier, result)
        except Exception as e:
            result.errors.append(f"Failed to parse NPS file: {e}")
        return result

    def _read_scheme(self, scheme_name: str, rows: list[dict], tier: str, result: ImportResult) -> None:
        for row in rows:
            txn = self._parse_transaction_row(row, scheme_name, tier)
            if txn is not None:
                result.transactions.append(txn)
            elif not self._is_balance(row) and (row["amount"] or row["units"]):
                result.warnings.append(
                    f"{scheme_name}: row not understood and left out: {row['date']} {row['description']}")
        self._check_total(scheme_name, rows, result)

    @staticmethod
    def _is_balance(row: dict) -> bool:
        return re.match(r"(opening|closing) balance", row["description"], re.I) is not None

    def _check_total(self, scheme_name: str, rows: list[dict], result: ImportResult) -> None:
        """Opening units plus every row must give the closing units printed."""
        printed = {row["description"].split()[0].lower(): self._parse_amount(row["units"])
                   for row in rows if self._is_balance(row)}
        closing = next((r for r in rows if re.match("closing balance", r["description"], re.I)), None)
        if closing and printed.get("closing") is not None and (day := self._parse_date(closing["date"])):
            result.closing_units.append(ClosingUnits(scheme_name, day, printed["closing"]))
        if printed.get("opening") is None or printed.get("closing") is None:
            return
        signs = {"BILLING": -1, "SWITCH_OUT": -1, "WITHDRAWAL": -1}
        moved = sum(signs.get(t.txn_type, 1) * (t.units or 0.0) for t in result.transactions if t.asset_name == scheme_name)
        if abs(printed["opening"] + moved - printed["closing"]) > 0.001:
            result.warnings.append(f"{scheme_name}: the rows do not add up to the closing units, so some may be missing.")

    def _detect_tier(self, lines: list[str]) -> str:
        for line in lines[:5]:
            if "Tier II" in line or "Tier 2" in line:
                return "II"
            if "Tier I" in line or "Tier 1" in line:
                return "I"
        return "I"

    def _find_transaction_section(self, lines: list[str]) -> Optional[list[str]]:
        for i, line in enumerate(lines):
            if line.strip().startswith("Transaction Details"):
                return lines[i + 1:]
        return None

    def _parse_scheme_blocks(
        self, lines: list[str]
    ) -> list[tuple[str, list[dict]]]:
        """Returns [(scheme_name, [row_dicts]), ...]"""
        schemes: list[tuple[str, list[dict]]] = []
        current_scheme: Optional[str] = None
        current_rows: list[dict] = []
        header_seen = False

        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue

            # Check if this is a scheme name line
            if self._is_scheme_name(stripped):
                if current_scheme is not None and current_rows:
                    schemes.append((current_scheme, current_rows))
                current_scheme = stripped
                current_rows = []
                header_seen = False
                continue

            # Check if this is the header line
            if stripped.startswith("Date,Description"):
                header_seen = True
                continue

            if header_seen and current_scheme and "," in stripped:
                parts = self._split_csv_line(stripped)
                if len(parts) >= 2:
                    current_rows.append(
                        {
                            "date": parts[0].strip(),
                            "description": parts[1].strip(),
                            "amount": parts[2].strip() if len(parts) > 2 else "",
                            "nav": parts[3].strip() if len(parts) > 3 else "",
                            "units": parts[4].strip() if len(parts) > 4 else "",
                        }
                    )

        if current_scheme is not None and current_rows:
            schemes.append((current_scheme, current_rows))

        return schemes

    def _is_scheme_name(self, line: str) -> bool:
        upper = line.upper()
        return (
            "," not in line
            and ("SCHEME" in upper or "FUND" in upper)
            and "TIER" in upper
            and not line.startswith("Date")
        )

    def _split_csv_line(self, line: str) -> list[str]:
        reader = csv.reader(io.StringIO(line))
        return next(reader, [])

    @staticmethod
    def _parse_date(s: str):
        """Accept %d-%b-%Y, %d-%b-%y, %Y-%m-%d, and %d/%m/%Y."""
        s = (s or "").strip()
        for fmt in ("%d-%b-%Y", "%d-%b-%y", "%Y-%m-%d", "%d/%m/%Y"):
            try:
                return datetime.strptime(s, fmt).date()
            except ValueError:
                continue
        return None

    def _parse_amount(self, s: str) -> Optional[float]:
        if not s:
            return None
        s = s.strip().replace(",", "")
        negative = s.startswith("(") and s.endswith(")")
        if negative:
            s = s[1:-1]
        try:
            val = float(s)
            return -val if negative else val
        except ValueError:
            return None

    def _build_notes(
        self,
        tier: str,
        txn_type: str,
        desc: str,
        txn_date,
    ) -> str:
        """Build the notes string according to the spec."""
        tier_label = f"Tier {tier}"

        if txn_type == "BILLING":
            # Extract quarter info from "Billing for Q2 2023-2024"
            match = re.search(r'(Q\d\s+\d{4}-\d{4})', desc, re.IGNORECASE)
            if match:
                return f"{tier_label} | {match.group(1)}"
            return f"{tier_label} | Billing"

        if txn_type in ("SWITCH_IN", "SWITCH_OUT"):
            if "scheme preference change" in desc.lower():
                return f"{tier_label} | Scheme Preference Change"
            return f"{tier_label} | Rebalancing"

        if txn_type == "WITHDRAWAL":
            return f"{tier_label} | Withdrawal"

        if txn_type == "CONTRIBUTION":
            desc_lower = desc.lower()

            # Check for voluntary contribution
            if "voluntary" in desc_lower:
                month_abbr = txn_date.strftime("%b")
                year = txn_date.year
                return f"{tier_label} | {month_abbr} {year} | Voluntary Contribution"

            # Check for arrear contribution
            if "arrear" in desc_lower:
                month_abbr = txn_date.strftime("%b")
                year = txn_date.year
                return f"{tier_label} | {month_abbr} {year} | Arrear"

            # Try to extract month/year from description: "By Contribution for March2025"
            match = re.search(r'for ([A-Za-z]+)(\d{4})', desc, re.IGNORECASE)
            if match:
                month_str = match.group(1)
                year_str = match.group(2)
                try:
                    month_abbr = datetime.strptime(month_str, "%B").strftime("%b")
                    return f"{tier_label} | {month_abbr} {year_str}"
                except ValueError:
                    pass

            # Fallback: use transaction date
            month_abbr = txn_date.strftime("%b")
            year = txn_date.year
            return f"{tier_label} | {month_abbr} {year}"

        return tier_label

    def _parse_transaction_row(
        self, row: dict, scheme_name: str, tier: str
    ) -> Optional[ParsedTransaction]:
        desc = row["description"]
        desc_lower = desc.lower()

        # 1. Skip opening/closing balance
        if "opening balance" in desc_lower or "closing balance" in desc_lower:
            return None

        # Parse date (accept %d-%b-%Y, %Y-%m-%d, and %d/%m/%Y)
        txn_date = self._parse_date(row["date"])
        if txn_date is None:
            return None

        amount = self._parse_amount(row["amount"])
        units = self._parse_amount(row["units"])
        nav = self._parse_amount(row["nav"])

        if amount is None:
            return None

        # 2. BILLING: "billing" in desc
        if "billing" in desc_lower:
            txn_type = "BILLING"
            # Billing is negative (charge) — keep sign from CSV (parentheses = negative)
            # amount already parsed with correct sign

        # 3. SWITCH_IN
        elif "by switch in" in desc_lower or desc_lower.startswith("credit of units in") or (
            "scheme preference change" in desc_lower and desc.strip().lower().startswith("by")
        ):
            txn_type = "SWITCH_IN"
            # Positive in CSV → flip to negative (outflow)
            if amount > 0:
                amount = -amount

        # 4. SWITCH_OUT
        elif "to switch out" in desc_lower or desc_lower.startswith("scheme change as per") or (
            "scheme preference change" in desc_lower and desc.strip().lower().startswith("to")
        ):
            txn_type = "SWITCH_OUT"
            # Negative in CSV → flip to positive (inflow)
            if amount < 0:
                amount = -amount

        # 5. WITHDRAWAL
        elif "withdrawal" in desc_lower:
            txn_type = "WITHDRAWAL"
            # Negative (parens) in CSV → flip to positive (inflow)
            if amount < 0:
                amount = -amount

        # 6. CONTRIBUTION
        elif "contribution" in desc_lower or "tier-2" in desc_lower:
            txn_type = "CONTRIBUTION"
            # Positive in CSV → flip to negative (outflow)
            if amount > 0:
                amount = -amount

        # 7. Unknown: log warning and skip
        else:
            logger.warning("NPS: unrecognized transaction: %s", desc)
            return None

        # Generate stable txn_id via SHA-256
        hash_input = f"{scheme_name}|{txn_date}|{desc}|{amount}"
        txn_hash = hashlib.sha256(hash_input.encode()).hexdigest()
        txn_id = f"nps_{txn_hash}"

        notes = self._build_notes(tier, txn_type, desc, txn_date)

        return ParsedTransaction(
            source="nps",
            asset_name=scheme_name,
            asset_identifier=scheme_name,
            asset_type="NPS",
            txn_type=txn_type,
            date=txn_date,
            units=abs(units) if units is not None else None,
            price_per_unit=nav,
            amount_inr=amount,
            txn_id=txn_id,
            notes=notes,
        )
