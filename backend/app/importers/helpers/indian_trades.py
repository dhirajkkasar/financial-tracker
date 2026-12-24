"""What a trade on an Indian exchange is called here, whichever file of the broker it comes from."""
from __future__ import annotations

from datetime import date

# Gold ETFs traded on NSE — classified as GOLD (price via NSE ticker, shown in Gold tab)
GOLD_ETF_SYMBOLS: frozenset[str] = frozenset({
    "GOLDBEES", "GOLDSHARE", "IPGETF", "PGULD", "GOLDCASE",
    "BSLGOLDETF", "LICMFGOLD", "KOTAKGOLD", "HDFCGOLD",
    "AXISGOLD", "NIPPONIGOLD", "SBIGOLD", "GOLD1D",
})


def asset_type_of(symbol: str) -> str:
    symbol = symbol.strip().upper()
    if symbol.startswith("SGB"):        # Sovereign Gold Bonds
        return "SGB"
    return "GOLD" if symbol in GOLD_ETF_SYMBOLS else "STOCK_IN"


def trade_ids(broker: str, number: str, day: date, side: str) -> tuple[str, str]:
    """(ID, the ID it was stored under before). Exchanges use a trade number again on other days, so it needs the date."""
    return f"{broker}_v2_{number}_{day:%Y%m%d}_{side}", f"{broker}_{number}"
