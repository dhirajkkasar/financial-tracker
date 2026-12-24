"""Which emails to trust, and the files inside them. Pure functions; email text is never acted on."""
from __future__ import annotations

import email
import re
import email.policy
from dataclasses import dataclass
from email.utils import getaddresses
from typing import Collection, Optional

from app.services.inbox.mailbox import MessageHeader

# Providers whose emails are used, by the domain that must have signed them.
PROVIDER_DOMAINS = ("cdslstatement.com", "proteantech.in", "camsonline.com", "interactivebrokers.com", "paasa.co", "mfcentral.com",
                    "reportsmailer.zerodha.net")

_FILE_TYPES = (".pdf", ".csv")
# Paasa's "order executed" email: the trade is in the text, not in an attachment
ORDER_EMAIL = re.compile(r"^(BUY|SELL) ([A-Z][A-Z.]{0,9})\s*\n.*summary of your recent (?:buy|sell) order for", re.M)
_MAX_DEPTH = 3      # an email inside an email inside an email


@dataclass(frozen=True)
class Attachment:
    filename: str
    content: bytes


_GMAIL = ("gmail.com", "googlemail.com")


def mailbox(address: str) -> str:
    """One spelling per mailbox. Gmail ignores dots and anything after a plus, and googlemail.com is gmail.com."""
    local, _, domain = address.strip().lower().rpartition("@")
    if domain in _GMAIL:
        return local.split("+")[0].replace(".", "") + "@gmail.com"
    return f"{local}@{domain}" if local else domain


def _within(domain: str, parent: str) -> bool:
    return domain == parent or domain.endswith("." + parent)


def distrust_reason(header: MessageHeader, member_addresses: Collection[str]) -> Optional[str]:
    """Why this email must not be used, or None. The sender's own domain has to have signed it."""
    if header.sent_from_here:
        return None     # Gmail does not sign what an account sends to itself
    sender = header.sender.lower()
    domain = sender.rpartition("@")[2]
    if mailbox(sender) in {mailbox(a) for a in member_addresses}:
        expected = domain
    else:
        expected = next((p for p in PROVIDER_DOMAINS if _within(domain, p)), None)
        if expected is None:
            return "sender is not on the list"
    if not any(_within(signed, expected) for signed in header.dkim_domains):
        return "the sender's signature could not be verified"
    return None


def recipients(raw: bytes) -> list[str]:
    msg = email.message_from_bytes(raw)
    return [mailbox(a) for _, a in getaddresses([str(v) for v in msg.get_all("To") or []])]


def attachments(raw: bytes) -> list[Attachment]:
    """PDF and CSV files in the email, including those in emails attached to it."""
    return _files(email.message_from_bytes(raw, policy=email.policy.compat32), _MAX_DEPTH)


def _files(msg, depth: int) -> list[Attachment]:
    found = []
    for part in msg.walk():     # goes into attached emails (message/rfc822) by itself
        if part.is_multipart():
            continue
        name = " ".join((part.get_filename() or "").split())
        content = part.get_payload(decode=True) or b""
        if name.lower().endswith(".eml") and depth:
            found += _files(email.message_from_bytes(content, policy=email.policy.compat32), depth - 1)
        elif name.lower().endswith(_FILE_TYPES):
            found.append(Attachment(name, content))
        elif not name and part.get_content_type() == "text/plain":
            text = content.decode(part.get_content_charset() or "utf-8", errors="replace")
            ticker = ORDER_EMAIL.search(text)
            if ticker:          # the email itself is the statement: Paasa's "order executed"
                found.append(Attachment(f"{ticker[2]} order executed.txt", text.encode()))
    return found
