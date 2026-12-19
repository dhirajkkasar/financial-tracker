"""Prices and SBI exchange rates for valuing foreign shares (Schedule FA).

Only a ticker symbol ever leaves the machine.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Protocol

import httpx
import yfinance as yf

from app.engine.itr.foreign_valuation import MarketHistory, parse_sbi_rates

# SBI publishes a daily rate sheet but no history; this public archive (MIT) reads
# the TT buying rate from each sheet and links the original PDF.
SBI_USD_RATES_URL = (
    "https://raw.githubusercontent.com/sahilgupta/sbi-fx-ratekeeper/main/"
    "csv_files/SBI_REFERENCE_RATES_USD.csv"
)


# The price source has no address for funds. The fund house's own:
_VANGUARD = ("100 Vanguard Boulevard, Malvern, PA", "19355")
_ISHARES = ("400 Howard Street, San Francisco, CA", "94105")
_INVESCO = ("3500 Lacey Road, Downers Grove, IL", "60515")
_STATE_STREET = ("One Congress Street, Boston, MA", "02114")
FUND_ADDRESSES = (
    dict.fromkeys(("VOO", "VTI", "VT", "VXUS", "VUG", "VTV", "VGT", "VYM", "VIG", "VEA", "VWO", "BND"), _VANGUARD)
    | dict.fromkeys(("IVV", "IJH", "IJR", "IWM", "IEFA", "AGG", "SOXX"), _ISHARES)
    | dict.fromkeys(("QQQ", "QQQM"), _INVESCO) | dict.fromkeys(("SPY", "SPYM", "XLK"), _STATE_STREET)
)


class IForeignMarketData(Protocol):
    def history(self, symbol: str, start: date) -> MarketHistory: ...
    def usd_rates(self) -> dict[date, float]: ...


class ForeignMarketData:
    def history(self, symbol: str, start: date) -> MarketHistory:
        """Daily closes from a little before ``start`` until today."""
        ticker = yf.Ticker(symbol)
        try:
            frame = ticker.history(
                start=(start - timedelta(days=10)).isoformat(), auto_adjust=False, actions=True
            )
        except Exception as exc:  # yfinance raises a variety of network/parse errors
            raise ValueError("Could not fetch its price history") from exc
        if frame.empty:
            raise ValueError("No price history found")

        def column(name: str) -> dict[date, float]:
            if name not in frame:
                return {}
            return {ts.date(): float(v) for ts, v in frame[name].items() if v > 0}

        try:
            info = ticker.info or {}
        except Exception:     # the address is a convenience; the values do not need it
            info = {}
        address, zip_code = FUND_ADDRESSES.get(symbol.upper(), ("", ""))
        address = address or ", ".join(str(info[k]) for k in ("address1", "city", "state") if info.get(k))
        return MarketHistory(
            closes=column("Close"), dividends=column("Dividends"), splits=list(column("Stock Splits")),
            name=info.get("longName") or "", address=address, zip_code=zip_code or str(info.get("zip") or ""),
            is_fund=info.get("quoteType") == "ETF",
        )

    def usd_rates(self) -> dict[date, float]:
        try:
            resp = httpx.get(SBI_USD_RATES_URL, timeout=30, follow_redirects=True)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise ValueError("Could not fetch the SBI exchange rates") from exc
        return parse_sbi_rates(resp.text)
