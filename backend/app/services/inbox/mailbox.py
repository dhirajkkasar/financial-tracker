"""Reading the statements mailbox. Nothing here can change, move or delete an email."""
from __future__ import annotations

import email
import email.header
import email.policy
import imaplib
import logging
import re
import ssl
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from email.utils import parseaddr, parsedate_to_datetime
from typing import Callable, Collection, Optional, Protocol

from app.services.inbox.secret_store import ISecretStore

logger = logging.getLogger(__name__)

ADDRESS, APP_PASSWORD = "mailbox_address", "mailbox_app_password"

_HOST, _TIMEOUT, _BATCH = "imap.gmail.com", 30, 200
_RESULTS_FROM = "mx.google.com"


class MailboxError(Exception):
    """The mailbox could not be read. The message is safe to show: it never contains a secret."""


@dataclass(frozen=True)
class MessageHeader:
    key: str                        # stays the same between checks
    sender: str
    subject: str
    received_at: Optional[datetime]
    dkim_domains: tuple[str, ...]   # domains Gmail confirmed as having signed the message
    sent_from_here: bool = False    # Gmail has it under Sent: written by this account, not only claiming to be


class IMailbox(Protocol):
    def headers(self, skip: Collection[str]) -> list[MessageHeader]:
        """Every message in the mailbox except those with a key in `skip`. Raises MailboxError."""
        ...

    def fetch(self, keys: list[str]) -> dict[str, bytes]:
        """The complete messages. Raises MailboxError."""
        ...


def dkim_domains(results: list[str]) -> tuple[str, ...]:
    """Domains whose DKIM signature Gmail verified, from the Authentication-Results headers.

    Gmail puts its own header first; any below may have been written by the sender. Quoted text
    and comments are dropped before reading it, because they can repeat the sender's own words.
    """
    if not results:
        return ()
    text = re.sub(r'"(?:\\.|[^"\\])*"', "", str(results[0]))
    while (stripped := re.sub(r"\([^()]*\)", "", text)) != text:
        text = stripped
    if re.search(r'["()]', text):
        return ()       # unbalanced: cannot tell what is a result and what is not
    server, *parts = text.split(";")
    if server.strip().lower() != _RESULTS_FROM:
        return ()
    found = []
    for part in parts:
        m = re.match(r"\s*dkim=pass\s(?:.*\s)?header\.[id]=(?:[^\s@]*@)?([\w.-]+)(?:\s|$)", part, re.S)
        if m and m[1].lower() not in found:
            found.append(m[1].lower())
    return tuple(found)


def parse_header(key: str, raw: bytes, sent_from_here: bool = False) -> MessageHeader:
    msg = email.message_from_bytes(raw, policy=email.policy.compat32)
    try:
        received = parsedate_to_datetime(msg["Date"])
        if received.tzinfo is not None:     # this computer's local time, like the schedule's runs
            received = received.astimezone().replace(tzinfo=None)
    except (TypeError, ValueError):
        received = None
    try:
        subject = str(email.header.make_header(email.header.decode_header(msg["Subject"] or "")))
    except (LookupError, ValueError):
        subject = str(msg["Subject"])
    return MessageHeader(key=key, sender=parseaddr(str(msg["From"] or ""))[1],
                         subject=" ".join(subject.split()), received_at=received,
                         dkim_domains=dkim_domains(msg.get_all("Authentication-Results") or []),
                         sent_from_here=sent_from_here)


def _connect():
    # Without a context imaplib does not check the certificate, and could hand the password to an impostor.
    return imaplib.IMAP4_SSL(_HOST, timeout=_TIMEOUT, ssl_context=ssl.create_default_context())


def _connection_problem(exc: Exception) -> str:
    if isinstance(exc, TimeoutError):
        return "Gmail took too long to answer. Try again in a minute."
    if isinstance(exc, ssl.SSLCertVerificationError):
        return "Could not confirm Gmail's identity, so nothing was sent. A VPN, proxy or antivirus may be in the way."
    if isinstance(exc, imaplib.IMAP4.abort):
        return "Gmail dropped the connection. Try again in a minute."
    return "Could not reach Gmail. Check the internet connection and try again."


class GmailMailbox:
    """Gmail over IMAP with an app password."""

    def __init__(self, secrets: ISecretStore, connect: Callable = _connect):
        self._secrets = secrets
        self._connect = connect

    def headers(self, skip: Collection[str]) -> list[MessageHeader]:
        with self._inbox() as (conn, validity):
            return self._read_headers(conn, validity, skip)

    def fetch(self, keys: list[str]) -> dict[str, bytes]:
        if not keys:
            return {}
        with self._inbox() as (conn, validity):
            if any(k.partition(":")[0] != validity for k in keys):
                raise MailboxError("Gmail renumbered the mailbox. Check again to read it afresh.")
            # One at a time: statements are large.
            return {k: raw for k in keys for raw in self._fetch(conn, [k.partition(":")[2]], "BODY.PEEK[]").values()}

    @contextmanager
    def _inbox(self):
        address, password = self._secrets.get(ADDRESS), self._secrets.get(APP_PASSWORD)
        if not address or not password:
            raise MailboxError("The mailbox is not set up yet. Run: fintrack inbox setup")
        try:
            conn = self._connect()
            try:
                self._login(conn, address, password)
                yield conn, self._open(conn)
            finally:
                with suppress(OSError, imaplib.IMAP4.error):    # must not hide the real reason
                    conn.logout()
        except (OSError, imaplib.IMAP4.abort) as exc:
            logger.warning("Mailbox connection failed: %r", exc)
            raise MailboxError(_connection_problem(exc)) from exc
        except imaplib.IMAP4.error as exc:
            raise MailboxError("Gmail sent an unexpected answer while reading the mailbox.") from exc

    @staticmethod
    def _login(conn, address: str, password: str) -> None:
        try:
            conn.login(address, password)
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error as exc:
            raise MailboxError("Gmail refused the sign-in. Check the address, and create a new app password "
                               "if this one was removed or the Google password was changed.") from exc

    @staticmethod
    def _open(conn) -> str:
        # readonly: Gmail itself then rejects any change, including marking a message as read.
        status, _ = conn.select("INBOX", readonly=True)
        if status != "OK":
            raise MailboxError("Gmail did not open the inbox.")
        # Message numbers are only unique together with this value.
        return conn.response("UIDVALIDITY")[1][0].decode()

    @classmethod
    def _read_headers(cls, conn, validity: str, skip: Collection[str]) -> list[MessageHeader]:
        uids = [u for u in cls._search(conn, "ALL") if f"{validity}:{u}" not in skip]
        sent = set(cls._search(conn, "X-GM-RAW", '"in:sent"')) if uids else set()
        messages = []
        for i in range(0, len(uids), _BATCH):
            batch = cls._fetch(conn, uids[i:i + _BATCH], "BODY.PEEK[HEADER]")
            messages += [parse_header(f"{validity}:{uid}", raw, uid in sent) for uid, raw in batch.items()]
        return messages

    @staticmethod
    def _search(conn, *criteria: str) -> list[str]:
        status, found = conn.uid("SEARCH", *criteria)
        if status != "OK":
            raise MailboxError("Gmail did not list the inbox.")
        return (found[0] or b"").decode().split()

    @staticmethod
    def _fetch(conn, uids: list[str], what: str) -> dict[str, bytes]:
        status, data = conn.uid("FETCH", ",".join(uids), f"(UID {what})")
        if status != "OK":
            raise MailboxError("Gmail did not return the messages.")
        return {re.search(rb"UID (\d+)", item[0])[1].decode(): item[1] for item in data if isinstance(item, tuple)}
