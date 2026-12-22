"""Paasa: a US investing account whose trades Interactive Brokers carries out.

Paasa sends no statement with transactions. Each trade comes as an "order executed" email, whose text the inbox
turns into a .txt file (`ORDER_EMAIL` in `services/inbox/message.py`). The weekly snapshot PDF lists holdings only:
it is compared with the Paasa trades in the tracker, never imported.

- The trade date is New York's: Paasa prints the fill time in IST, so a fill at 00:23 on 11 Jun is a 10 Jun trade
- Rupees at SBI's rate for the month before, as for IBKR. The estimated brokerage is part of the cost or comes off the proceeds
- txn_id: paasa_ + hash of ticker, fill time, shares and price, so the same email twice is one trade
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.importers.base import DematHolding, ImportResult, ParsedTransaction
from app.importers.ibkr_csv_importer import IBKRTradesImporter
from app.importers.registry import register_importer

PAASA_ID_PREFIX = "paasa_"
_IST, _NEW_YORK = ZoneInfo("Asia/Kolkata"), ZoneInfo("America/New_York")
_MONEY = r"\$\s*([\d,]+(?:\.\d+)?)"


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def _field(pattern: str, text: str, what: str) -> re.Match:
    found = re.search(pattern, text, re.M | re.I)
    if not found:
        raise ValueError(f"the order email has no {what}")
    return found


def trade_day(filled: str) -> date:
    """'11 Jun 2026 12:23 am' in IST -> the day in New York."""
    at = datetime.strptime(" ".join(filled.split()).upper(), "%d %b %Y %I:%M %p").replace(tzinfo=_IST)
    return at.astimezone(_NEW_YORK).date()


@register_importer
class PaasaOrderImporter(IBKRTradesImporter):
    """One "order executed" email. Exchange rates, as for IBKR: {"2026-05": 85.0}."""
    source = "paasa_order"
    asset_type = "STOCK_US"
    format = "txt"

    @staticmethod
    def extract_required_month_years(file_bytes: bytes) -> list[str]:
        try:
            filled = _field(r"^Filled at\s+(.+?)\s*$", file_bytes.decode("utf-8", errors="replace"), "fill time")[1]
            return [trade_day(filled).strftime("%Y-%m")]
        except ValueError:
            return []

    def parse(self, file_bytes: bytes) -> ImportResult:
        result = ImportResult(source=self.source)
        try:
            result.transactions.append(self._order(file_bytes.decode("utf-8", errors="replace")))
        except ValueError as exc:
            result.errors.append(str(exc)[:1].upper() + str(exc)[1:] + ".")
        return result

    def _order(self, text: str) -> ParsedTransaction:
        head = _field(r"^(BUY|SELL) ([A-Z][A-Z.]{0,9})\s*$", text, "BUY or SELL line")
        side, ticker = head[1], head[2]
        name = _field(r"order for (.+?):\s*$", text, "security name")[1].strip()
        shares = _number(_field(r"^Shares\s+([\d,.]+)", text, "number of shares")[1])
        price = _number(_field(rf"^Average price\s+{_MONEY}", text, "average price")[1])
        gross = _number(_field(rf"^(?:Buy|Sell) amount\s+{_MONEY}", text, "amount")[1])
        fee_found = re.search(rf"^Est\. brokerage fee\s+{_MONEY}", text, re.M | re.I)
        fee = _number(fee_found[1]) if fee_found else 0.0
        filled = _field(r"^Filled at\s+(.+?)\s*$", text, "fill time")[1]
        try:
            day = trade_day(filled)
        except ValueError:
            raise ValueError(f"the fill time '{filled}' is not in the expected form") from None
        if shares <= 0:
            raise ValueError("the order has no shares")

        month = day.strftime("%Y-%m")
        rate = self.exchange_rates.get(month) if self.exchange_rates else None
        if rate is None and self.exchange_rates:
            raise ValueError(f"no exchange rate for {month}")
        amount = 0.0
        if rate:
            amount = -(gross + fee) * rate if side == "BUY" else max(gross - fee, 0.0) * rate
        key = f"paasa|{ticker}|{' '.join(filled.split()).upper()}|{shares:.6f}|{price:.4f}|{side}"
        return ParsedTransaction(
            source=self.source,
            asset_name=ticker,
            asset_identifier=ticker,
            asset_type="STOCK_US",
            txn_type=side,
            date=day,
            units=shares,
            price_per_unit=price,
            forex_rate=rate,
            amount_inr=amount,
            txn_id=PAASA_ID_PREFIX + hashlib.sha256(key.encode()).hexdigest()[:16],
            notes=f"Paasa {side.lower()} of {name}, est. brokerage ${fee:g}",
        )


@register_importer
class PaasaSnapshotImporter(IBKRTradesImporter):
    """The weekly snapshot: holdings to compare with the Paasa trades in the tracker. Adds nothing."""
    source = "paasa"
    asset_type = "STOCK_US"
    format = "pdf"

    def validate(self, result: ImportResult):
        from app.importers.base import ValidationResult
        return ValidationResult(is_valid=not result.errors, errors=result.errors, required_inputs={})

    @staticmethod
    def extract_required_month_years(file_bytes: bytes) -> list[str]:
        return []

    def parse(self, file_bytes: bytes) -> ImportResult:
        from app.services.inbox.identify import _pdf_text       # the same text the inbox identified it by
        result = ImportResult(source=self.source)
        text = _pdf_text(file_bytes)
        period = re.search(r"^(\d{1,2} \w+ \d{4}) - (\d{1,2} \w+ \d{4})\s*$", text, re.M)
        if not period:
            result.errors.append("The weekly snapshot has no period.")
            return result
        end = datetime.strptime(period[2], "%d %B %Y").date()
        lines = text.splitlines()
        for i, line in enumerate(lines):
            ticker = re.match(rf"^([A-Z][A-Z.]{{0,9}}) {_MONEY} avg\.", line)
            quantity = re.match(rf"^([\d,]+(?:\.\d+)?) {_MONEY} {_MONEY}\s*$", lines[i - 1]) if i else None
            if ticker and quantity:
                name = re.sub(rf"\s+{_MONEY}.*$", "", lines[i - 2]) if i > 1 else ticker[1]
                result.account.append(DematHolding(isin=ticker[1], name=name, day=end, units=_number(quantity[1])))
        if not result.account and "direct investing" in text.lower() and re.search(r"avg\.", text):
            result.warnings.append("The holdings in the weekly snapshot could not be read.")
        result.period_end = end
        return result
