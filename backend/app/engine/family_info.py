"""Which holdings the family's cards do not mention yet. Pure: names in, missing cards out."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional


@dataclass(frozen=True)
class Holding:
    member_id: Optional[int]
    asset_type: str
    name: str
    identifier: Optional[str] = None
    bank: Optional[str] = None      # deposits only


@dataclass(frozen=True)
class Card:
    member_id: Optional[int]        # None: shared by the household
    category: str
    text: str                       # everything written on it


@dataclass(frozen=True)
class MissingCard:
    member_id: Optional[int]
    category: str                   # the kind of card to add
    holding: str


@dataclass(frozen=True)
class _Need:
    category: str
    holding: str
    any_of: tuple[str, ...]         # a card with any of these words is enough
    only_in: Optional[str] = None   # when the word is common, the kind of card it must be on


def _need(h: Holding) -> _Need:
    first_word = (h.name.split() or [h.name])[0]
    if h.asset_type in ("FD", "RD") and h.bank:
        name = re.sub(r"\s+bank$", "", _plain(h.bank), flags=re.I)
        return _Need("BANK", name, (name,), only_in="BANK")
    if h.asset_type == "MF":
        return _Need("MF_FOLIO", first_word, (first_word,), only_in="MF_FOLIO")
    if h.asset_type in ("STOCK_US", "RSU"):
        ticker = h.identifier or h.name
        return _Need("ACCOUNT", ticker, (ticker,))
    if h.asset_type in ("STOCK_IN", "SGB") or (h.asset_type == "GOLD" and re.fullmatch(r"IN[A-Z0-9]{10}", h.identifier or "")):
        return _Need("ACCOUNT", "Demat account", ("demat",))
    if h.asset_type == "GOLD":
        return _Need("ACCOUNT", "Physical gold", ("gold",))
    if h.asset_type == "NPS":
        return _Need("ACCOUNT", "NPS", ("nps", "pran"))
    if h.asset_type == "EPF":
        return _Need("ACCOUNT", "EPF", ("epf", "uan"))
    if h.asset_type == "PPF":
        return _Need("ACCOUNT", "PPF", ("ppf",))
    if h.asset_type == "REAL_ESTATE":
        return _Need("PROPERTY", h.name, (first_word,), only_in="PROPERTY")
    return _Need("ACCOUNT", h.name, (h.name,))


def _plain(text: str) -> str:
    return re.sub(r"state bank of india", "SBI", text, flags=re.I).strip()


def _mentions(card: Card, word: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", _plain(card.text), re.I) is not None


def missing_cards(holdings: Iterable[Holding], cards: Iterable[Card]) -> list[MissingCard]:
    cards = list(cards)
    missing: dict[MissingCard, None] = {}       # keeps the order, each once
    for h in holdings:
        need = _need(h)
        covered = any(
            card.member_id in (None, h.member_id)
            and need.only_in in (None, card.category)
            and any(_mentions(card, word) for word in need.any_of)
            for card in cards
        )
        if not covered:
            missing[MissingCard(h.member_id, need.category, need.holding)] = None
    return list(missing)
