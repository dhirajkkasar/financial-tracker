"""The USD/INR rate for a month's foreign trades: SBI's TT buying rate at the end of the month before.

Income-tax rules ask for the rate on the last day of the preceding month. SBI does not publish on
every day, so it is the last one published, provided that is close to the month's end.
"""
from __future__ import annotations

import time
from datetime import date, timedelta
from typing import Callable, Iterable, Protocol

from app.middleware.error_handler import ValidationError

_MAX_GAP = timedelta(days=7)        # an older one means the archive missed the end of the month
_KEEP_SECONDS = 3600


class IUsdRates(Protocol):
    def usd_rates(self) -> dict[date, float]: ...


class IMonthlyRates(Protocol):
    def for_months(self, months: Iterable[str]) -> dict[str, tuple[date, float]]: ...


class SbiMonthlyRates:
    def __init__(self, source: IUsdRates, clock: Callable[[], float] = time.monotonic):
        self._source = source
        self._clock = clock
        self._cached: tuple[float, dict[date, float]] | None = None

    def _published(self) -> dict[date, float]:
        if self._cached is None or self._clock() - self._cached[0] > _KEEP_SECONDS:
            self._cached = (self._clock(), self._source.usd_rates())
        return self._cached[1]

    def for_months(self, months: Iterable[str]) -> dict[str, tuple[date, float]]:
        """{"2026-05": (day published, rate)}. An error names every month whose rate is missing."""
        months = sorted(set(months))
        ends = {m: date.fromisoformat(f"{m}-01") - timedelta(days=1) for m in months}
        try:
            published = self._published() if months else {}
        except ValueError as exc:
            raise ValidationError(f"{exc}. Needed: {_names(ends.values())}.") from exc
        newest = max(published, default=date.min)
        found, missing = {}, []
        for month, end in ends.items():
            day = max((d for d in published if end - _MAX_GAP <= d <= end), default=None)
            if day is None or (newest <= end and day != end):       # later days of that month may still come
                missing.append(end)
            else:
                found[month] = (day, published[day])
        if missing:
            raise ValidationError(f"There is no SBI exchange rate for the end of {_names(missing)}.")
        return found


def _names(ends: Iterable[date]) -> str:
    return ", ".join(f"{d:%B %Y}" for d in ends)
