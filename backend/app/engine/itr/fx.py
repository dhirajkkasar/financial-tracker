"""Rule 115 foreign-exchange conversion (foreign currency -> INR).

The income-tax rules convert foreign amounts to INR at the SBI **TT Buy** rate,
never at a market spot rate, and they pick the month by rule:

* capital gains — the rate on the last day of the month **preceding** the month
  of transfer (``rule115_rate``);
* everything else — the rate for the month of the event (``ttbr_rate``).

The rate table is user-maintained (see ``app/config/fx/sbi_ttbr.yaml``); a missing
month falls back to the closest **earlier** month and, failing that, the conversion
is refused rather than guessed. An explicit override always wins.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import yaml

DEFAULT_FX_PATH = Path("app/config/fx/sbi_ttbr.yaml")


class MissingFxRateError(ValueError):
    """No TT Buy rate is available for the currency/month (and none earlier)."""


def load_ttbr(path: Path | str | None = None) -> dict[str, dict[str, float]]:
    """Read ``{currency: {"YYYY-MM": rate}}``; an absent/empty file means no rates."""
    path = Path(path if path is not None else DEFAULT_FX_PATH)
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text()) or {}
    rates = raw.get("rates") or {}
    return {
        str(cur).upper(): {str(m): float(v) for m, v in (months or {}).items()}
        for cur, months in rates.items()
    }


def _month_key(on: date) -> str:
    return f"{on.year:04d}-{on.month:02d}"


def ttbr_rate(
    currency: str, on: date, *, path: Path | str | None = None
) -> float:
    """The TT Buy rate for ``currency`` in the month of ``on`` (or the month before).

    Raises :class:`MissingFxRateError` when neither that month nor any earlier one
    has an entry — a wrong rate is worse than a refusal.
    """
    table = load_ttbr(path)
    months = table.get(str(currency).upper())
    if not months:
        raise MissingFxRateError(
            f"No TT Buy rates for {currency!r} in {path or DEFAULT_FX_PATH} — add the "
            f"month(s) from the SBI TT Buy card, or pass an explicit fx_rate"
        )
    wanted = _month_key(on)
    eligible = sorted(m for m in months if m <= wanted)
    if not eligible:
        raise MissingFxRateError(
            f"No TT Buy rate for {currency!r} on or before {wanted} in "
            f"{path or DEFAULT_FX_PATH} (earliest entry is {min(months)}) — add it or "
            f"pass an explicit fx_rate"
        )
    return months[eligible[-1]]


def rule115_rate(
    currency: str, on: date, *, path: Path | str | None = None
) -> float:
    """The Rule 115 rate for a capital-gains transfer dated ``on``.

    Rule 115 uses the TT Buy rate of the last day of the month **preceding** the
    month of transfer, i.e. the month that contains ``on``'s first day minus one.
    """
    preceding_month_end = date(on.year, on.month, 1) - timedelta(days=1)
    return ttbr_rate(currency, preceding_month_end, path=path)


def convert_inr(
    amount: float,
    currency: str,
    on: date,
    *,
    capital_gains: bool = False,
    override: float | None = None,
    path: Path | str | None = None,
) -> float:
    """Convert ``amount`` of ``currency`` to INR, honouring an explicit override."""
    if override is not None:
        return float(amount) * float(override)
    code = str(currency).upper()
    if code == "INR":
        return float(amount)
    rate = (
        rule115_rate(code, on, path=path) if capital_gains
        else ttbr_rate(code, on, path=path)
    )
    return float(amount) * rate
