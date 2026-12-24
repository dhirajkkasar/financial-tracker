"""What a file is, whose it is, and how to open it. Pure functions over bytes; nothing touches the disk."""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

import pdfplumber
import pypdfium2
import pypdfium2.raw as pdfium_c

from app.services.inbox.message import ORDER_EMAIL

logger = logging.getLogger(__name__)

# Kinds an importer can read today. The value is the importer's source name.
IMPORTABLE = {"paasa", "paasa_order", "cas", "cdsl", "mfcentral", "epf", "ppf", "nps", "zerodha", "ibkr", "fidelity_open", "fidelity_closed", "sbi_fd", "icici_fd", "hdfc_fd"}


class CannotRead(Exception):
    """Why a file could not be opened. Safe to show."""


@dataclass(frozen=True)
class Person:
    id: int
    pan: str
    name: str
    birth_date: Optional[date]
    addresses: tuple[str, ...]


@dataclass(frozen=True)
class Opened:
    content: bytes                      # without password
    text: str
    password_owners: frozenset[int]     # members whose details made the password that worked


def _letters(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower())[:4]


def _passwords(people: list[Person], cams_password: Optional[str]) -> dict[str, frozenset[int]]:
    """Every password a provider might have used, with the members it is made from."""
    found: dict[str, set[int]] = {}
    for p in people:
        found.setdefault(p.pan.upper(), set()).add(p.id)                                        # CDSL
        found.setdefault(p.pan.lower(), set()).add(p.id)                                        # MFU
        if p.birth_date:
            letters = _letters(p.name)
            found.setdefault(letters + p.birth_date.strftime("%d%m"), set()).add(p.id)          # NPS
            found.setdefault(letters + p.birth_date.strftime("%Y"), set()).add(p.id)            # Paasa
    for p in people:        # ICICI: a HUF's file has the karta's name with the HUF's own date
        for other in people:
            if p.birth_date and p.pan[3:4].upper() == "H":
                found.setdefault(_letters(other.name) + p.birth_date.strftime("%d%m"), {p.id})
    if cams_password:
        found.setdefault(cams_password, set())                                                  # CAMS
    return {pw: frozenset(ids) for pw, ids in found.items()}


def open_file(filename: str, content: bytes, people: list[Person], cams_password: Optional[str]) -> Opened:
    if not filename.lower().endswith(".pdf"):
        return Opened(content, content.decode("utf-8-sig", errors="replace"), frozenset())
    for password, owners in {None: frozenset(), **_passwords(people, cams_password)}.items():
        try:
            doc = pypdfium2.PdfDocument(content, password=password)
        except pypdfium2.PdfiumError:
            if pdfium_c.FPDF_GetLastError() == pdfium_c.FPDF_ERR_PASSWORD:
                continue
            raise CannotRead("the file is damaged or not a real PDF") from None
        try:
            if password is not None:
                unlocked = io.BytesIO()
                doc.save(unlocked, flags=pdfium_c.FPDF_REMOVE_SECURITY)
                content = unlocked.getvalue()
        finally:
            doc.close()
        return Opened(content, _pdf_text(content), owners)
    raise CannotRead("no saved password opens it")


def _pdf_text(content: bytes) -> str:
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            return "\n".join(page.extract_text() or "" for page in pdf.pages)
    except Exception as exc:
        logger.warning("PDF text could not be read: %s", type(exc).__name__)
        raise CannotRead("the file is damaged or not a real PDF") from None


def file_kind(filename: str, text: str) -> Optional[str]:
    """Which statement this is, from its content. Names of senders and files are not relied on."""
    if filename.lower().endswith(".txt"):
        return "paasa_order" if ORDER_EMAIL.search(text) else None
    return _pdf_kind(text) if filename.lower().endswith(".pdf") else _csv_kind(text)


def _csv_kind(text: str) -> Optional[str]:
    lines = text.splitlines()
    header = re.sub(r"<[^>]+>", "", lines[0] if lines else "").lower().replace('"', "").replace(" ", "")
    columns = set(header.split(","))
    if {"dateacquired", "datesoldortransferred"} <= columns:
        return "fidelity_closed"
    if {"dateacquired", "costbasis", "sharesource"} <= columns:
        return "fidelity_open"
    if {"tradeid", "transactiontype", "tradeprice"} <= columns:
        return "ibkr"
    if {"symbol", "trade_type", "trade_id"} <= columns:
        return "zerodha"
    if "nps transaction statement" in (lines[0].lower() if lines else ""):
        return "nps"
    if re.search(r"product\s*:.*ppf", "\n".join(lines[:15]), re.I):
        return "ppf"
    return None


def _pdf_kind(text: str) -> Optional[str]:
    t = re.sub(r"\s+", " ", text).lower()
    if "opening unit balance" in t and "folio no" in t:
        return "cas"
    if "consolidated account statement" in t and "cdsl demat account" in t:
        return "cdsl"
    if "consolidated transaction statement (cots)" in t:
        return "mfu"
    if "consolidated account statement" in t and "summary of holdings as on" in t and "during the period" in t:
        return "mfcentral"
    if "contract note" in t and "trade no" in t:
        return "zerodha" if "zerodha broking" in t else "contract_note"
    if "nps transaction statement" in t:
        return "nps"
    if "passbook" in t and re.search(r"provident fund|epfo", t):
        return "epf"
    if "paasa" in t or ("weekly snapshot" in t and "direct investing" in t):
        return "paasa"
    if "depositconfirmation/renewaladvice" in t.replace(" ", ""):       # one layout comes out without spaces
        return "hdfc_fd"
    if re.search(r"(fixed|term) deposit", t):
        for bank, kind in (("hdfc bank", "hdfc_fd"), ("icici bank", "icici_fd"), ("state bank of india", "sbi_fd")):
            if bank in t:
                return kind
    return None


_PAN = r"[A-Z]{5}\d{4}[A-Z]"
_FD_HOLDER = re.compile(r"^(?:Name Customer Number\n(.+?) \d{6,}|(.+?) Primary Customer ID\b.*|"
                        r"Name ?and ?Holding ?pattern (.+))$", re.M)      # SBI, ICICI, HDFC
_HOLDER = re.compile(r"(?:(?:subscriber|holder|customer|depositor|member)(?:'s)?\s+name|member\s+id\s*/\s*name)\W+(.+)", re.I)


def _named(text: str, people: list[Person]) -> set[int]:
    if re.search(r"\bHUF\b", text):
        people = [p for p in people if p.pan[3:4].upper() == "H"]       # it is also in the karta's name
    return {p.id for p in people if re.search(rf"\b{re.escape(p.name)}\b", text, re.I)}


def _holder(printed: str, people: list[Person]) -> set[int]:
    """Whose name this is. The first name decides: a middle name is often another member's."""
    if not re.search(r"\bHUF\b", printed):
        name = re.sub(r"^(M/?S|MRS?|MISS|DR|SHRI|SMT)\b\.?\s*", "", printed.strip(), flags=re.I)
        end = r"\b" if " " in name else ""
        first = {p.id for p in people if re.match(re.escape(p.name) + end, name, re.I)}
        if first:
            return first
    return _named(printed, people)


def find_member(opened: Opened, people: list[Person], sent_to_or_from: list[str],
                subject: str = "") -> tuple[Optional[int], Optional[str]]:
    """(member ID, None), or (None, why it is not certain).

    PANs and the password that worked come first, then the printed holder name, then a name in the
    subject (pass it only for emails the household wrote), then the email address. A name elsewhere proves nothing by itself: nominees are members too.
    """
    pans = set(re.findall(rf"\b{_PAN}\b", opened.text))
    certain = {p.id for p in people if p.pan in pans} | set(opened.password_owners)
    if len(certain) > 1:
        return None, "it matches more than one member"
    if certain:
        return certain.pop(), None
    if re.search(rf"PAN\s*:?\s*{_PAN}\b", opened.text):
        return None, "it belongs to a PAN that is not in the tracker"

    holders = _HOLDER.findall(opened.text) + ["".join(groups) for groups in _FD_HOLDER.findall(opened.text)]
    if holders:
        named = set().union(*(_holder(h, people) for h in holders))
        if len(named) == 1:
            return named.pop(), None
        return None, "it matches more than one member" if named else "the holder's name is not a member's"

    by_address = _named(subject, people) or {p.id for p in people if set(p.addresses) & set(sent_to_or_from)}
    mentioned = _named(opened.text, people)
    if len(by_address) != 1 or (mentioned and not by_address & mentioned):
        return None, "cannot tell whose it is"
    return by_address.pop(), None
