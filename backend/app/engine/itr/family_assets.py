"""Schedule AL figures from the Family page: homes, vehicles, loans and life insurance.

Cards hold free text, so amounts and dates are read as people write them. What a card
lacks becomes a note; nothing is guessed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable, Optional

_UNITS = {"cr": 1e7, "crore": 1e7, "crores": 1e7, "l": 1e5, "lac": 1e5, "lacs": 1e5, "lakh": 1e5, "lakhs": 1e5}
_DATES = ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y")


@dataclass(frozen=True)
class FamilyCard:
    category: str
    label: str
    fields: dict[str, Any]

    def get(self, name: str) -> str:
        """A field's text, whatever the case of its name."""
        return next((str(v).strip() for k, v in self.fields.items() if k.strip().lower() == name.lower() and v), "")


@dataclass
class FamilyAssets:
    amounts: dict[str, int] = field(default_factory=dict)
    immovable: list[dict] = field(default_factory=list)
    sources: dict[str, list[str]] = field(default_factory=dict)     # where each figure comes from
    notes: list[str] = field(default_factory=list)                  # what a card lacks

    def add(self, name: str, value: float, source: str) -> None:
        self.amounts[name] = self.amounts.get(name, 0) + round(value)
        self.sources.setdefault(name, []).append(source)


def amount(text: Any) -> Optional[float]:
    """``₹25,00,000``, ``1 cr`` or ``7 lakh`` in rupees."""
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*([a-z]*)", str(text or "").lower())
    return float(m[1].replace(",", "")) * _UNITS.get(m[2], 1) if m else None


def _day(text: str) -> Optional[date]:
    for style in _DATES:
        try:
            return datetime.strptime(text.strip(), style).date()
        except ValueError:
            continue
    return None


def owed_on(balance: float, as_of: date, rate_pct: float, emi: float, day: date) -> float:
    """A loan's balance on ``day``, from the one known ``as_of``: an EMI is paid each month."""
    growth = 1 + rate_pct / 1200
    months = (as_of.year - day.year) * 12 + as_of.month - day.month
    for _ in range(abs(months)):
        balance = (balance + emi) / growth if months > 0 else max(0.0, balance * growth - emi)
    return balance


def family_assets(cards: Iterable[FamilyCard], end: date, tracked_property: list[dict]) -> FamilyAssets:
    """One member's cards as Schedule AL wants them on ``end``. ``tracked_property`` is the tracker's real estate."""
    out = FamilyAssets()
    tracked = list(tracked_property)
    cards = list(cards)
    loans = [c for c in cards if c.category == "LOAN"]
    if loans and not any(_owed(c, end) for c in loans):
        out.amounts["liabilities"] = 0
    for card in cards:
        if card.category == "PROPERTY":
            _property(out, card, end, tracked)
        elif card.category == "VEHICLE":
            if not _after(card, "Bought On", end):
                _at_cost(out, card)
        elif card.category == "LOAN":
            _loan(out, card, end)
        elif card.category == "INSURANCE":
            _insurance(out, card, end)
    for p in tracked:
        out.immovable.append(p)
        out.sources.setdefault("immovable", []).append(f"{p['description']}: from the tracker")
    return out


def _after(card: FamilyCard, name: str, end: date) -> bool:
    day = _day(card.get(name))
    return bool(day and day > end)


def _property(out: FamilyAssets, card: FamilyCard, end: date, tracked: list[dict]) -> None:
    first = card.label.split()[0].lower()
    same = next((p for p in tracked if p["description"].lower().split()[:1] == [first]), None)
    if same:
        tracked.remove(same)
    if _after(card, "Date Acquired", end):
        return
    cost = amount(card.get("Cost")) or (same or {}).get("amount")
    if not cost:
        out.notes.append(f"{card.label} is on your Family page without a cost: add \"Cost\" there, or its details here")
        return
    share = amount(card.get("Share"))
    owners = card.get("Owners") or card.get("Owner")
    if share is None and re.search(r"[/&,;]|\band\b", owners, re.I):
        out.notes.append(f"{card.label} has more than one owner: add your \"Share\" of the cost (for example 50%) on the Family page")
        return
    share = 100.0 if share is None else min(share, 100.0)
    out.immovable.append({"description": card.label, "amount": round(cost * share / 100), **_address(card.get("Address"))})
    out.sources.setdefault("immovable", []).append(f"{card.label}: {share:g}% of Rs {cost:,.0f}")


def _address(text: str) -> dict:
    """The form's cells, from an address written as house, area, city and PIN code."""
    pin = re.search(r"\b(\d{3})\s?(\d{3})\b\.?$", text)
    parts = [p.strip(" -") for p in (text[:pin.start()] if pin else text).split(",") if p.strip(" -")]
    if not pin or len(parts) < 3:
        return {}
    return {"line1": parts[0], "area": ", ".join(parts[1:-1]), "city": parts[-1], "pin": int(pin[1] + pin[2])}


def _at_cost(out: FamilyAssets, card: FamilyCard) -> None:
    if cost := amount(card.get("Cost")):
        out.add("vehicles", cost, f"{card.label}: Rs {cost:,.0f}")
    else:
        out.notes.append(f"{card.label} is on your Family page without a cost: add \"Cost\" there if it is yours")


def _owed(card: FamilyCard, end: date) -> bool:
    return card.get("Status").lower() not in ("closed", "paid", "repaid") and not _after(card, "Started On", end)


def _loan(out: FamilyAssets, card: FamilyCard, end: date) -> None:
    if not _owed(card, end):
        return
    balance, as_of = amount(card.get("Balance Owed")), _day(card.get("Balance As Of"))
    if balance is None or as_of is None:
        out.notes.append(f"{card.label} is open: add \"Balance Owed\" and \"Balance As Of\" on the Family page")
        return
    source = f"{card.label}: Rs {balance:,.0f} on {as_of:%d/%m/%Y}"
    if (as_of.year, as_of.month) != (end.year, end.month):
        rate, emi = amount(card.get("Interest Rate")), amount(card.get("EMI"))
        if rate is None or emi is None:
            out.notes.append(f"{card.label}: add \"Interest Rate\" and \"EMI\" to work out what was owed on {end:%d/%m/%Y}")
            return
        balance = owed_on(balance, as_of, rate, emi, end)
        if borrowed := amount(card.get("Amount")):
            balance = min(balance, borrowed)
        source += f", worked out for {end:%d/%m/%Y} at {rate:g}% with an EMI of Rs {emi:,.0f}"
    out.add("liabilities", balance, source)


def _insurance(out: FamilyAssets, card: FamilyCard, end: date) -> None:
    if "life" not in f"{card.label} {card.get('Type')}".lower() and "term" not in card.label.lower():
        return
    premium, start = amount(card.get("Annual Premium")), _day(card.get("Started On"))
    if premium is None or start is None:
        lacking = " and ".join(f'"{name}"' for name, value in (("Annual Premium", premium), ("Started On", start)) if value is None)
        out.notes.append(f"{card.label}: add {lacking} on the Family page. The form asks for the premiums paid, not the cover")
        return
    if start <= end:
        paid = end.year - start.year + ((end.month, end.day) >= (start.month, start.day))
        out.add("insurance", premium * paid, f"{card.label}: {paid} yearly premiums of Rs {premium:,.0f}")
