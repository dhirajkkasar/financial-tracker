import hashlib
import io
import logging
import re
from collections import Counter
from datetime import datetime
from typing import Optional

import pdfplumber

from app.importers.base import ParsedTransaction, ParsedFundSnapshot, ImportResult, BaseImporter
from app.importers.registry import register_importer
from app.middleware.error_handler import ValidationError
from app.engine.mf_scheme_lookup import lookup_by_isin
from app.engine.mf_classifier import classify_mf

logger = logging.getLogger(__name__)

# IDs from before this prefix hashed the wording too and cannot be recomputed; see
# services/imports/cas_reconciler.py for how those rows are recognised.
CAS_ID_PREFIX = "cas_v2_"

# Statement units are printed to 3 decimals.
_UNIT_TOLERANCE = 0.002


def face_value_ratio(description: str) -> Optional[float]:
    """New units per old unit for a face-value change, e.g. Rs.1000 -> Rs.100 gives 10.

    The statement prints the change as a switch out plus a switch in; only the "in" row
    carries the ratio, so applying every ratio found never applies one change twice.
    """
    if "SWITCH OUT" in description.upper():
        return None
    m = re.search(r"FACE VALUE.*?FROM\s+RS\.?\s*([\d,.]+)\s+TO\s+RS\.?\s*([\d,.]+)", description, re.I)
    if not m:
        return None
    old, new = (float(v.replace(",", "").rstrip(".")) for v in m.groups())
    return old / new if new else None


class _Scheme:
    """One folio + scheme section of the statement, with its running unit balance."""

    def __init__(self, folio: str, pan: Optional[str]):
        self.folio = folio
        self.pan = pan
        self.header: list[str] = []
        self.isin: Optional[str] = None
        self.name = ""
        self.balance: Optional[float] = None    # None until the opening balance is read
        self.unread = 0                         # breaks in the running balance

    @property
    def is_segregated(self) -> bool:
        return "SEGREGATED" in self.name.upper()


@register_importer
class CASImporter(BaseImporter):
    source = "cas"
    asset_type = "MF"
    format = "pdf"
    """Parses CAMS/KFintech Consolidated Account Statement PDFs."""

    FOLIO_PATTERN = re.compile(r"Folio No:\s*(.+?)\s*(?:PAN:\s*([A-Z]{5}\d{4}[A-Z])?.*)?$")
    DATE_LINE_PATTERN = re.compile(r"^(\d{2}-[A-Za-z]+-\d{4})\s+(.+)")
    # Brackets mean "reduces": redemptions, reversals, payouts.
    NUMBER_TOKEN = re.compile(r"\([\d,]+\.\d+\)|(?<![\w.])[\d,]+\.\d+")
    SCHEME_PREFIX_PATTERN = re.compile(r"^[A-Z0-9]{2,10}-(?=\S)")
    CLOSING_BALANCE_PATTERN = re.compile(
        r"Closing Unit Balance:\s*([\d,]+\.?\d*)"
        r"\s+NAV on (\d{2}-[A-Za-z]+-\d{4}):\s*INR\s*([\d,]+\.?\d*)"
        r"\s+Total Cost Value:\s*([\d,]+\.?\d*)"
        r"\s+Market Value on \d{2}-[A-Za-z]+-\d{4}:\s*INR\s*([\d,]+\.?\d*)"
    )

    def __init__(self, **_kwargs):
        pass

    def parse(self, file_bytes: bytes, filename: str = "") -> ImportResult:
        result = ImportResult(source="cas")
        try:
            result = self.parse_text(self._extract_text(file_bytes))
        except ValidationError as e:
            result.errors.append(str(e))
            logger.warning("CAS parse error: %s", e)
        except Exception as e:
            result.errors.append(f"Failed to parse CAS PDF: {e}")
            logger.warning("CAS parse error: %s", e)
        return result

    def _extract_text(self, file_bytes: bytes) -> str:
        all_text = []
        try:
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                for page in pdf.pages:
                    text = page.extract_text()
                    if text:
                        all_text.append(text)
        except Exception as e:
            msg = str(e).lower()
            if "encrypt" in msg or "password" in msg:
                raise ValidationError(
                    "CAS PDF is password-protected – remove password (PAN+DOB) before import"
                )
            raise
        return "\n".join(all_text)

    def parse_text(self, text: str) -> ImportResult:
        """Parse statement text (what pdfplumber extracts from the PDF)."""
        result = ImportResult(source="cas")
        scheme: Optional[_Scheme] = None
        seen: Counter = Counter()

        for line in (raw.strip() for raw in text.split("\n")):
            if not line:
                continue
            folio_match = self.FOLIO_PATTERN.search(line)
            if folio_match:
                scheme = _Scheme(re.sub(r"\s+", "", folio_match.group(1)), folio_match.group(2))
                continue
            if scheme is None:
                continue

            if "Opening Unit Balance:" in line:
                self._read_header(scheme)
                numbers = self._numbers(line)
                scheme.balance = numbers[0] if numbers else 0.0
            elif scheme.balance is None:
                scheme.header.append(line)
            elif "Closing Unit Balance:" in line:
                self._close(scheme, line, result)
                scheme = None
            elif scheme.isin and "***" not in line:   # *** marks notices, stamp duty, STT
                for txn in self._parse_row(line, scheme):
                    txn.txn_id = self._txn_id(scheme.folio, txn, seen)
                    result.transactions.append(txn)
        return result

    def _read_header(self, scheme: _Scheme) -> None:
        """Scheme name and ISIN from the lines between the folio and the nominees.

        The column break puts "Registrar : CAMS" in the middle of a wrapped line, so the
        block is joined and the registrar removed before anything is matched.
        """
        lines = []
        for line in scheme.header:
            if line.startswith("Nominee"):
                break
            lines.append(line)
        if len(lines) > 1 and "ISIN:" not in lines[0]:
            lines = lines[1:]                          # holder name
        block = re.sub(r"\s*Registrar\s*:\s*(CAMS\b)?|\bKFINTECH\b", " ", " ".join(lines))
        m = re.search(r"ISIN:\s*(I\s*N\s*F\s*(?:[A-Z0-9]\s*){9})", block)
        scheme.isin = re.sub(r"\s", "", m.group(1)) if m else None
        name = re.split(r"\s*-?\s*ISIN:", block)[0].strip()
        name = self.SCHEME_PREFIX_PATTERN.sub("", name)
        name = re.sub(r"\s*\(\s*(?:Non\s*-?\s*)?Demat\s*\)", "", name)
        scheme.name = re.sub(r"\s+", " ", name).strip().rstrip("-").strip() or scheme.isin or ""

    def _close(self, scheme: _Scheme, line: str, result: ImportResult) -> None:
        snap = self._parse_closing_balance(line, scheme.isin, scheme.name)
        if snap:
            snap.holder_pan = scheme.pan
            result.snapshots.append(snap)
            if abs((scheme.balance or 0.0) - snap.closing_units) > _UNIT_TOLERANCE:
                scheme.unread += 1
        if scheme.unread:
            result.warnings.append(
                f"{scheme.name} (folio {scheme.folio}): {scheme.unread} row(s) could not be read, so its "
                "transactions do not add up to the closing balance. Its returns may be wrong.")

    @classmethod
    def _numbers(cls, text: str) -> list[float]:
        return [cls._number(m.group()) for m in cls.NUMBER_TOKEN.finditer(text)]

    @staticmethod
    def _number(token: str) -> float:
        value = float(token.strip("()").replace(",", ""))
        return -value if token.startswith("(") else value

    def _parse_row(self, line: str, scheme: _Scheme) -> list[ParsedTransaction]:
        """Read "date description [amount units price] balance" and check it against the running balance."""
        date_match = self.DATE_LINE_PATTERN.match(line)
        txn_date = self._parse_cas_date(date_match.group(1)) if date_match else None
        if txn_date is None:
            return []
        rest = date_match.group(2)
        tokens = list(self.NUMBER_TOKEN.finditer(rest))
        values = [self._number(t.group()) for t in tokens]
        price: Optional[float] = None
        if len(values) >= 4:
            amount, units, price, balance = values[-4:]
            description = rest[:tokens[-4].start()].strip()
        elif len(values) == 2:
            description = rest[:tokens[0].start()].strip()
            balance = values[1]
            if "CREATION OF UNITS" in description.upper():
                amount, units = 0.0, values[0]
            else:                                   # cash paid out, no units redeemed
                amount, units = values[0], 0.0
        else:
            if values:
                scheme.unread += 1
            return []

        txn_type = self._map_transaction_type(description, units, amount)
        if txn_type != "SPLIT" and abs((scheme.balance or 0.0) + units - balance) > _UNIT_TOLERANCE:
            scheme.unread += 1
        scheme.balance = balance
        return self._build(scheme, txn_date, txn_type, description, amount, units, price)

    def _build(self, scheme, txn_date, txn_type, description, amount, units, price) -> list[ParsedTransaction]:
        stated_amount, stated_units = abs(amount), abs(units)
        split_ratio = None
        if txn_type == "SPLIT":
            # Non-cash marker: no units or amount of its own, but earlier units are rescaled.
            amount_inr, out_units, price = 0, None, None
            split_ratio = face_value_ratio(description)
        elif units > 0 and scheme.is_segregated:
            # Segregated units are split off the main fund, which keeps the whole cost.
            # Some statements still print a notional purchase amount: not money paid.
            txn_type, amount_inr, out_units, price = "BONUS", 0.0, stated_units, None
        else:
            out_units = stated_units
            amount_inr = -stated_amount if txn_type in ("BUY", "SIP", "SWITCH_IN") else stated_amount

        lookup = lookup_by_isin(scheme.isin)
        scheme_code, category = lookup if lookup else (None, None)

        def txn(type_, units_, price_, amount_) -> ParsedTransaction:
            return ParsedTransaction(
                source="cas", asset_name=scheme.name, asset_identifier=scheme.isin, isin=scheme.isin,
                asset_type="MF", txn_type=type_, date=txn_date, units=units_, price_per_unit=price_,
                amount_inr=amount_, notes=description, mfapi_scheme_code=scheme_code,
                scheme_category=category, asset_class=classify_mf(category).value if lookup else None,
                split_ratio=split_ratio, stated_amount_inr=stated_amount, stated_units=stated_units,
                holder_pan=scheme.pan,
            )

        txns = [txn(txn_type, out_units, price, amount_inr)]
        if txn_type == "BUY" and self._is_reinvestment(description):
            # The fund paid the dividend and spent it on units: a purchase at cost (for tax)
            # matched by a dividend, so no money left the investor's pocket.
            txns.append(txn("DIVIDEND", None, None, stated_amount))
        return txns

    @staticmethod
    def _txn_id(folio: str, txn: ParsedTransaction, seen: Counter) -> str:
        """Identity of a statement row: folio, date, units and amount.

        Deliberately excludes the description, scheme name and ISIN, which fund houses
        reword between statements. Genuinely identical rows are told apart by their order.
        """
        kind = "dividend" if txn.txn_type == "DIVIDEND" and txn.units is None and txn.stated_units else (
            "split" if txn.txn_type == "SPLIT" else "")
        key = f"{folio}|{txn.date}|{round(txn.stated_amount_inr * 100)}|{txn.stated_units:.3f}|{kind}"
        seen[key] += 1
        digest = hashlib.sha256(f"{key}|{seen[key]}".encode()).hexdigest()
        return f"{CAS_ID_PREFIX}{digest}"

    def _parse_closing_balance(
        self, line: str, isin: Optional[str], scheme_name: Optional[str]
    ) -> Optional[ParsedFundSnapshot]:
        if not isin:
            logger.warning("Cannot parse closing balance without ISIN for line: %s", line)
            return None
        m = self.CLOSING_BALANCE_PATTERN.search(line)
        if not m:
            logger.warning("Closing balance pattern not matched for line: %s", line)
            return None
        try:
            closing_units = float(m.group(1).replace(",", ""))
            nav_date = self._parse_cas_date(m.group(2))
            if nav_date is None:
                raise ValueError(f"Unparseable NAV date: {m.group(2)}")
            nav_price = float(m.group(3).replace(",", ""))
            total_cost = float(m.group(4).replace(",", ""))
            market_value = float(m.group(5).replace(",", ""))
        except (ValueError, IndexError) as e:
            logger.warning("Error parsing closing balance: %s", e)
            return None
        return ParsedFundSnapshot(
            isin=isin,
            asset_name=scheme_name or isin,
            date=nav_date,
            closing_units=closing_units,
            nav_price_inr=nav_price,
            market_value_inr=market_value,
            total_cost_inr=total_cost,
        )

    @staticmethod
    def _parse_cas_date(s: str):
        """Accept both abbreviated (%d-%b-%Y) and full (%d-%B-%Y) English month names."""
        s = s.strip()
        for fmt in ("%d-%b-%Y", "%d-%B-%Y"):
            try:
                return datetime.strptime(s, fmt).date()
            except ValueError:
                continue
        # Case-insensitive fallback: normalise month token case (e.g. "JAN" → "Jan")
        try:
            parts = s.split("-")
            if len(parts) == 3:
                day, mon, year = parts
                mon_norm = mon[:1].upper() + mon[1:].lower()
                for fmt in ("%d-%b-%Y", "%d-%B-%Y"):
                    try:
                        return datetime.strptime(f"{day}-{mon_norm}-{year}", fmt).date()
                    except ValueError:
                        continue
        except Exception:
            pass
        return None

    @staticmethod
    def _is_reinvestment(description: str) -> bool:
        d = description.upper()
        return "REINVEST" in d and ("IDCW" in d or "DIVIDEND" in d)

    def _map_transaction_type(self, description: str, units: float, amount: float) -> str:
        """Direction comes from the printed signs; wording only names the kind."""
        d = description.upper()
        # Face-value change is printed as a switch out + in but moves no money.
        if "FACE VALUE" in d or "SUB-DIVISION" in d or "SUBDIVISION" in d:
            return "SPLIT"
        if units == 0:                              # cash only
            return "DIVIDEND" if "DIVIDEND" in d or "IDCW" in d else "REDEMPTION"
        if units < 0 or (amount < 0):
            return "SWITCH_OUT" if re.search(r"(SWITCH|SHIFT)[\s-]*OUT", d) else "REDEMPTION"
        if re.search(r"(SWITCH|SHIFT)[\s-]*IN\b", d):
            return "SWITCH_IN"
        if "SYSTEMATIC" in d or "SIP" in d:
            return "SIP"
        return "BUY"
