from typing import ClassVar
from app.services.returns.strategies.asset_types.mf import MFStrategy
from app.services.returns.strategies.base import register_strategy


@register_strategy("GOLD")
class GoldStrategy(MFStrategy):
    """Physical gold and gold ETFs; the FY tax config decides the term of each lot."""
    # Physical gold: long-term after 24 months. ETFs: 12 (config). SGBs have their own strategy.
    stcg_days: ClassVar[int] = 730
