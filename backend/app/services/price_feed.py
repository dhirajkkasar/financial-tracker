import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher
import re
from typing import ClassVar, Optional, Protocol, runtime_checkable
from urllib import response

import httpx
import time
from sqlalchemy import URL
import yfinance as yf
from bs4 import BeautifulSoup

from app.models.asset import Asset, AssetType

logger = logging.getLogger(__name__)

TROY_OZ_TO_GRAMS = 31.1035


# ---------------------------------------------------------------------------
# Self-registering fetcher infrastructure
# ---------------------------------------------------------------------------

_FETCHER_REGISTRY: dict[str, type["BasePriceFetcher"]] = {}


def register_fetcher(cls):
    """Class decorator: register a fetcher for each of its declared asset_types."""
    for at in cls.asset_types:
        _FETCHER_REGISTRY[at] = cls
    return cls


class BasePriceFetcher(ABC):
    """
    Abstract base class for all price fetchers.

    Class variables (must be set on each concrete subclass):
        asset_types:         list of AssetType strings this fetcher handles
        staleness_threshold: timedelta after which a cached price is stale
    """
    asset_types: ClassVar[list[str]]
    staleness_threshold: ClassVar[timedelta]

    @abstractmethod
    def fetch(self, asset: Asset) -> Optional["PriceResult"]: ...


@dataclass
class PriceResult:
    price_inr: float
    source: str
    fetched_at: datetime = None

    def __post_init__(self):
        if self.fetched_at is None:
            self.fetched_at = datetime.utcnow()


@runtime_checkable
class PriceFetcher(Protocol):
    def fetch(self, asset: Asset) -> PriceResult | None: ...


@register_fetcher
class MFAPIFetcher(BasePriceFetcher):
    """Fetches MF NAV from mfapi.in."""
    asset_types: ClassVar[list[str]] = ["MF"]
    staleness_threshold: ClassVar[timedelta] = timedelta(days=1)
    BASE_URL = "https://api.mfapi.in/mf"

    def fetch(self, asset: Asset) -> PriceResult | None:
        if not asset.is_active:
            logger.info("MFAPIFetcher: skipping inactive asset %s", asset.name)
            return None

        scheme_code = asset.mfapi_scheme_code
        if not scheme_code:
            logger.warning("MFAPIFetcher: no scheme_code for %s — run import to resolve", asset.name)
            return None

        try:
            resp = httpx.get(f"{self.BASE_URL}/{scheme_code}/latest", timeout=60)
            if resp.status_code != 200:
                logger.warning("MFAPIFetcher: HTTP %s for scheme %s", resp.status_code, scheme_code)
                return None
            data = resp.json()
            if data.get("status") != "SUCCESS" or not data.get("data"):
                return None
            nav = float(data["data"][0]["nav"])
            return PriceResult(price_inr=nav, source="mfapi")
        except Exception as e:
            logger.warning("MFAPIFetcher: error fetching %s: %s", asset.name, e)
            return None


@register_fetcher
class YFinanceFetcher(BasePriceFetcher):
    """Fetches price from yfinance. For INR assets pass suffix='.NS', for USD pass suffix=''."""
    asset_types: ClassVar[list[str]] = ["STOCK_IN", "STOCK_US", "RSU", "GOLD", "SGB"]
    staleness_threshold: ClassVar[timedelta] = timedelta(hours=6)

    def __init__(self, suffix: str = ".NS", use_name_as_ticker: bool = False):
        self.suffix = suffix
        self.use_name_as_ticker = use_name_as_ticker

    @staticmethod
    def _get_price(ticker) -> float | None:
        """Try multiple yfinance price fields; fast_info.last_price fails for some exchanges."""
        # 1. fast_info (fastest, works for most US tickers)
        try:
            p = ticker.fast_info.last_price
            if p and p > 0:
                return p
        except Exception:
            pass
        # 2. info dict (slower, but reliable for NSE/BSE)
        try:
            info = ticker.info
            for key in ("currentPrice", "regularMarketPrice", "navPrice"):
                p = info.get(key)
                if p and p > 0:
                    return p
        except Exception:
            pass
        # 3. last close from recent history
        try:
            hist = ticker.history(period="5d")
            if not hist.empty:
                return float(hist["Close"].iloc[-1])
        except Exception:
            pass
        return None

    def fetch(self, asset: Asset) -> PriceResult | None:
        try:
            # Indian stocks: identifier is ISIN, but yfinance needs the NSE ticker (stored in name)
            ticker_base = asset.name if self.use_name_as_ticker else asset.identifier
            symbol = f"{ticker_base}{self.suffix}"
            ticker = yf.Ticker(symbol)
            raw_price = self._get_price(ticker)
            if raw_price is None:
                logger.warning("YFinanceFetcher: no price for %s", symbol)
                return None

            if self.suffix == "":
                # US stock — convert USD → INR
                forex = yf.Ticker("USDINR=X")
                rate = self._get_price(forex)
                if rate is None:
                    logger.warning("YFinanceFetcher: could not get USDINR rate")
                    return None
                price_inr = raw_price * rate
            else:
                price_inr = raw_price

            return PriceResult(price_inr=price_inr, source="yfinance")
        except Exception as e:
            logger.warning("YFinanceFetcher: error for %s: %s", asset.identifier, e)
            return None


class GoldFetcher:
    """Fetches gold price.

    - Gold ETFs (GOLDBEES, etc.): fetched directly from NSE via yfinance (price per ETF unit).
    - Physical gold, SGBs, other GOLD assets: GC=F → INR/gram (1 unit = 1 gram).
    """

    # NSE-listed gold ETFs whose unit price ≠ 1 gram — fetch via NSE ticker instead of GC=F
    _GOLD_ETF_TICKERS: frozenset[str] = frozenset({
        "GOLDBEES", "GOLDSHARE", "IPGETF", "PGULD", "GOLDCASE",
        "BSLGOLDETF", "LICMFGOLD", "KOTAKGOLD", "HDFCGOLD",
        "AXISGOLD", "NIPPONIGOLD", "SBIGOLD", "GOLD1D", "MAFANG",
    })

    def fetch(self, asset: Asset) -> PriceResult | None:
        ticker_name = (asset.name or "").strip().upper()
        if ticker_name in self._GOLD_ETF_TICKERS:
            # Use NSE market price for gold ETFs (unit price ≠ 1 gram)
            return YFinanceFetcher(suffix=".NS", use_name_as_ticker=True).fetch(asset)
        elif "SGB" in ticker_name:
            try:
                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "Accept-Language": "en-US,en;q=0.9",
                    "Referer": "https://www.nseindia.com/",
                    "Accept": "application/json",
                    "Connection": "keep-alive",
                }
                response = httpx.get(
                    "https://www.nseindia.com/api/sovereign-gold-bonds",
                    timeout=10, headers=headers,
                    follow_redirects=True,  # NSE redirects this to nseindia.in
                )
                row = next(
                    (r for r in response.json()["data"] if r.get("symbol") == ticker_name), None
                )
                if row is None:
                    logger.warning("GoldFetcher: %s is not in NSE's SGB list", ticker_name)
                    return None
                # A bond that has not traded today has no last price.
                for field in ("ltP", "prevClose"):
                    text = str(row.get(field) or "").replace(",", "").strip()
                    if text not in ("", "-") and float(text) > 0:
                        return PriceResult(price_inr=float(text), source="NSE_SGB")
                return None
            except Exception as e:
                logger.warning("GoldFetcher: error fetching SGB price: %s", e)
                return None
        else:
            try:
                time.sleep(1)
                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "Accept-Language": "en-US,en;q=0.9",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                    "Referer": "https://www.google.com/",
                    "Connection": "keep-alive"
                }
                url = "https://www.goodreturns.in/gold-rates/pune.html"

                response = httpx.get(url, headers=headers)

                logger.info(f"GoldFetcher: HTTP {response.status_code} for {url}")
                
                soup = BeautifulSoup(response.text, "html.parser")

                # Find all text blocks
                text = soup.get_text()

                if asset.identifier == "Gold22k":
                    # Regex to extract 22K price
                    match = re.search(r"22K\s+Gold\s*/g\s*₹([\d,]+)", text)
                    source = "GoodReturns_22K"
                elif asset.identifier == "Gold24k":
                    # Regex to extract 24K price
                    match = re.search(r"24K\s+Gold\s*/g\s*₹([\d,]+)", text)
                    source = "GoodReturns_24K"

                if match:
                    price = match.group(1)
                    price = int(price.replace(",", ""))
                    return PriceResult(price_inr=price, source=source)
                else:
                    logger.warning("GoldFetcher: price not found in page for %s", asset.identifier)
                    return None
            except Exception as e:
                logger.warning("GoldFetcher: error: %s", e)
                return None

@register_fetcher
class NPSNavFetcher(BasePriceFetcher):
    """Fetches NPS NAV from npsnav.in.

    Usage pattern (refresh_all):
      1. Call bulk_resolve_schemes(nps_assets) once → sets asset._resolved_nps_scheme_code on each.
      2. Call fetch(asset) per asset → only does the NAV call, no scheme lookup.

    Usage pattern (refresh_asset, standalone):
      fetch() falls back to a single /api/schemes call if no code is resolved yet.
    """

    asset_types: ClassVar[list[str]] = ["NPS"]
    staleness_threshold: ClassVar[timedelta] = timedelta(days=1)
    SCHEMES_URL = "https://npsnav.in/api/schemes"
    NAV_URL = "https://npsnav.in/api/{code}"

    def bulk_resolve_schemes(self, assets: list) -> None:
        """Fetch /api/schemes once and resolve scheme codes for all NPS assets.

        If asset.identifier already starts with 'SM', it is used directly without
        fuzzy matching. Otherwise, resolves via name fuzzy-match against /api/schemes.
        Sets asset._resolved_nps_scheme_code on every matched asset.
        """
        # Assets that already have a stored SM code skip scheme lookup entirely
        needs_lookup = []
        for asset in assets:
            if asset.identifier and asset.identifier.startswith("SM"):
                asset._resolved_nps_scheme_code = asset.identifier
                logger.info("NPSNavFetcher: %s → using stored code %s", asset.name, asset.identifier)
            else:
                needs_lookup.append(asset)

        if not needs_lookup:
            return

        schemes = self._fetch_schemes()
        if not schemes:
            return
        for asset in needs_lookup:
            code = self._best_match(asset.name, schemes)
            if code:
                if code != asset.identifier:
                    logger.info(
                        "NPSNavFetcher: %s → %s (was: %s)", asset.name, code, asset.identifier
                    )
                asset._resolved_nps_scheme_code = code
            else:
                logger.warning("NPSNavFetcher: no match for '%s'", asset.name)

    def fetch(self, asset: Asset) -> PriceResult | None:
        """Fetch NAV for a single asset. Uses _resolved_nps_scheme_code if set by
        bulk_resolve_schemes; falls back to a fresh /api/schemes lookup otherwise."""
        try:
            scheme_code = getattr(asset, "_resolved_nps_scheme_code", None)
            if not scheme_code:
                # Use stored SM code directly if available
                if asset.identifier and asset.identifier.startswith("SM"):
                    scheme_code = asset.identifier
                    asset._resolved_nps_scheme_code = scheme_code
                else:
                    # Standalone call (refresh_asset) — do a one-off resolution
                    schemes = self._fetch_schemes()
                    if schemes:
                        scheme_code = self._best_match(asset.name, schemes)
                        if scheme_code:
                            asset._resolved_nps_scheme_code = scheme_code
            if not scheme_code:
                logger.warning("NPSNavFetcher: could not resolve scheme code for '%s'", asset.name)
                return None

            resp = httpx.get(self.NAV_URL.format(code=scheme_code), timeout=10)
            if resp.status_code != 200:
                logger.warning("NPSNavFetcher: HTTP %s for scheme %s", resp.status_code, scheme_code)
                return None
            nav = float(resp.text.strip())
            return PriceResult(price_inr=nav, source="npsnav.in")
        except Exception as e:
            logger.warning("NPSNavFetcher: error fetching '%s': %s", asset.name, e)
            return None

    def _fetch_schemes(self) -> list | None:
        try:
            resp = httpx.get(self.SCHEMES_URL, timeout=10)
            if resp.status_code != 200:
                logger.warning("NPSNavFetcher: /api/schemes returned HTTP %s", resp.status_code)
                return None
            data = resp.json()
            return data if isinstance(data, list) else data.get("data", [])
        except Exception as e:
            logger.warning("NPSNavFetcher: failed to fetch schemes: %s", e)
            return None

    def _best_match(self, name: str, schemes: list) -> str | None:
        name_upper = name.upper()
        best_code, best_score = None, 0.0
        for entry in schemes:
            code, scheme_name = entry[0], entry[1].upper()
            score = SequenceMatcher(None, name_upper, scheme_name).ratio()
            if score > best_score:
                best_score = score
                best_code = code
        if best_score >= 0.6:
            return best_code
        return None


# Registry: maps AssetType → fetcher instance
FETCHER_REGISTRY: dict[AssetType, PriceFetcher] = {
    AssetType.MF:         MFAPIFetcher(),
    # STOCK_IN: identifier=ISIN, name=NSE ticker (e.g. "TCS") — use name as ticker
    AssetType.STOCK_IN:   YFinanceFetcher(suffix=".NS", use_name_as_ticker=True),
    # STOCK_US / RSU: identifier=ticker (e.g. "AAPL") — use identifier
    AssetType.STOCK_US:   YFinanceFetcher(suffix=""),
    AssetType.RSU:        YFinanceFetcher(suffix=""),
    AssetType.GOLD:       GoldFetcher(),
    AssetType.NPS:        NPSNavFetcher(),
    AssetType.SGB:        GoldFetcher(),   # NSE quote, by symbol in the asset name
}
# PPF, EPF, FD, RD, REAL_ESTATE → no entry = no price feed

# Staleness thresholds in minutes
STALE_MINUTES: dict[AssetType, int] = {
    AssetType.MF:        1440,   # 1 day
    AssetType.NPS:       1440,   # 1 day (NAV published daily)
    AssetType.STOCK_IN:   360,   # 6 hours
    AssetType.STOCK_US:   360,
    AssetType.RSU:        360,
    AssetType.GOLD:       360,
    AssetType.SGB:        360,
}
