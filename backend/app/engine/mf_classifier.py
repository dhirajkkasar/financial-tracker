from typing import Protocol, runtime_checkable

import logging
import re

from app.models.asset import AssetClass

logger = logging.getLogger(__name__)


def classify_mf(scheme_category: str | None) -> AssetClass:
    """Derive AssetClass from mfapi.in scheme_category string.

    Debt Scheme → DEBT.
    Hybrid conservative / debt-oriented (e.g. "Hybrid Scheme - Conservative Hybrid
    Fund") → DEBT (bond-heavy, taxed like debt).
    Debt-like keywords missed by the "Debt Scheme" prefix (liquid, money market,
    bond, gilt, credit, corporate) → DEBT.
    Everything else (Equity, other Hybrid, Other, Solution Oriented, unknown/None)
    → EQUITY (with a warning for unknown/None so misclassifications are visible).
    """
    if not scheme_category:
        logger.warning("classify_mf: empty/None scheme_category — defaulting to EQUITY")
        return AssetClass.EQUITY
    lowered = scheme_category.lower()
    if lowered.startswith("debt scheme"):
        return AssetClass.DEBT
    if "hybrid" in lowered and ("conservative" in lowered or "debt oriented" in lowered):
        return AssetClass.DEBT
    if any(kw in lowered for kw in ("liquid", "money market", "bond", "gilt", "credit", "corporate")):
        return AssetClass.DEBT
    if lowered.startswith(("equity scheme", "hybrid scheme", "other scheme", "solution oriented scheme")):
        return AssetClass.EQUITY
    logger.warning("classify_mf: unknown scheme_category %r — defaulting to EQUITY", scheme_category)
    return AssetClass.EQUITY


_OVERSEAS = re.compile(
    r"overseas|international|global|\bus\b|\bu\. ?s\.|nasdaq|nyse|s&p 500|hang seng|world|china|"
    r"europe|asian?\b|asean|emerging markets|japan|taiwan|brazil", re.I)
_PRECIOUS_METAL = re.compile(r"\bgold\b|\bsilver\b", re.I)
_INDIAN_INDEX = re.compile(r"msci india|bse india", re.I)
_BONDS = re.compile(r"treasury|\bdebt\b|\bbond\b", re.I)
_FUND_OF_FUNDS = re.compile(r"\bfof\b|funds? of funds?", re.I)
_ETF = re.compile(r"\betf\b|exchange traded", re.I)


def fund_tax_class(scheme_category: str, scheme_name: str) -> str | None:
    """Tax class of a fund that is sold as equity but holds under 65% in Indian shares.

    NON_EQUITY: overseas shares, gold or silver. NON_EQUITY_LISTED: the same as an ETF,
    long-term a year sooner. DEBT: overseas bonds. None: the fund's asset class decides.
    """
    if not scheme_category.startswith(("Other Scheme", "Equity Scheme")) or _INDIAN_INDEX.search(scheme_name):
        return None
    overseas = "overseas" in scheme_category.lower() or _OVERSEAS.search(scheme_name)
    if not overseas and not _PRECIOUS_METAL.search(scheme_name):
        return None
    if overseas and _BONDS.search(scheme_name):
        return "DEBT"
    listed = _ETF.search(scheme_name) and not _FUND_OF_FUNDS.search(scheme_name)
    return "NON_EQUITY_LISTED" if listed else "NON_EQUITY"


# ---------------------------------------------------------------------------
# ISchemeClassifier protocol + DefaultSchemeClassifier wrapper
# ---------------------------------------------------------------------------

@runtime_checkable
class ISchemeClassifier(Protocol):
    """Classifies an MF scheme category string into an AssetClass."""
    def classify(self, scheme_category: str) -> AssetClass: ...


class DefaultSchemeClassifier:
    """Wraps the module-level classify_mf function for DI injection."""

    def classify(self, scheme_category: str) -> AssetClass:
        return classify_mf(scheme_category)
