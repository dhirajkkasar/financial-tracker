"""Rupee rounding shared by the ITR schedules (no other ITR imports, so no cycles)."""
from decimal import ROUND_HALF_UP, Decimal


def rupees(x: float) -> int:
    """Nearest rupee, half-up — the Common Offline Utility's convention."""
    return int(Decimal(str(x or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
