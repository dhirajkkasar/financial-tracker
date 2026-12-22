"""InboxService — settings for the statements mailbox, and what is waiting in it."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from typing import Collection, Optional

from app.middleware.error_handler import AppError, ConflictError, ValidationError
from app.repositories.unit_of_work import IUnitOfWorkFactory
from app.schemas.inbox import (
    ConnectionTestResponse, IdentifiedFile, IdentifiedMessage, InboxSettingsResponse, InboxSettingsUpdate,
)
from app.services.inbox.identify import IMPORTABLE, CannotRead, Person, file_kind, find_member, open_file
from app.services.inbox.mailbox import ADDRESS, APP_PASSWORD, IMailbox, MailboxError, MessageHeader
from app.services.inbox.message import Attachment, attachments, distrust_reason, recipients, mailbox
from app.services.inbox.secret_store import ISecretStore

CAMS_PASSWORD = "cams_password"


def birth_date_key(member_id: int) -> str:
    return f"birth_date:{member_id}"


class MailboxUnavailable(AppError):
    status_code = 502
    code = "MAILBOX_UNAVAILABLE"


@dataclass(frozen=True)
class OpenedFile:
    header: MessageHeader
    digest: str                 # of the file as sent
    filename: str
    status: str                 # ready, waiting or duplicate
    reason: Optional[str]
    kind: Optional[str]
    member_id: Optional[int]
    content: bytes              # without password; empty when it could not be opened


@dataclass(frozen=True)
class OpenedMessage:
    header: MessageHeader
    reason: Optional[str]       # why it was ignored
    files: list[OpenedFile]


class InboxService:
    def __init__(self, uow_factory: IUnitOfWorkFactory, secrets: ISecretStore, mailbox: IMailbox):
        self._uow_factory = uow_factory
        self._secrets = secrets
        self._mailbox = mailbox

    def _member_ids(self) -> list[int]:
        with self._uow_factory() as uow:
            return [m.id for m in uow.members.list_all()]

    def settings(self) -> InboxSettingsResponse:
        """What is set. Says that a secret exists, never what it is."""
        return InboxSettingsResponse(
            address=self._secrets.get(ADDRESS),
            app_password_set=bool(self._secrets.get(APP_PASSWORD)),
            cams_password_set=bool(self._secrets.get(CAMS_PASSWORD)),
            members_with_birth_date=[i for i in self._member_ids() if self._secrets.get(birth_date_key(i))],
            member_addresses=self._addresses(),
        )

    def _addresses(self) -> dict[int, list[str]]:
        with self._uow_factory() as uow:
            return uow.member_addresses.by_member()

    def save_settings(self, body: InboxSettingsUpdate) -> InboxSettingsResponse:
        """Store what was given; anything left out keeps its saved value."""
        unknown = sorted((set(body.birth_dates) | set(body.member_addresses)) - set(self._member_ids()))
        if unknown:
            raise ValidationError(f"There is no member with ID {unknown[0]}.")
        wanted = {**self._addresses(), **body.member_addresses}
        every = [a for group in wanted.values() for a in group]
        if len(every) != len(set(every)):
            raise ValidationError("An email address can belong to only one member, and one of these already does.")
        values = {birth_date_key(i): day.isoformat() for i, day in body.birth_dates.items()}
        if body.address:
            values[ADDRESS] = body.address
        if body.app_password:
            values[APP_PASSWORD] = body.app_password.get_secret_value()
        if body.cams_password:
            values[CAMS_PASSWORD] = body.cams_password.get_secret_value()
        for name, value in values.items():
            self._secrets.set(name, value)
        if body.member_addresses:
            with self._uow_factory() as uow:
                uow.member_addresses.replace(body.member_addresses)
        return self.settings()

    def _unprocessed(self) -> list[MessageHeader]:
        with self._uow_factory() as uow:
            done = uow.inbox_messages.keys()
        return self._mailbox.headers(skip=done)

    def test_connection(self) -> ConnectionTestResponse:
        try:
            return ConnectionTestResponse(ok=True, unprocessed=len(self._unprocessed()))
        except MailboxError as exc:
            return ConnectionTestResponse(ok=False, reason=str(exc))

    def _people(self) -> list[Person]:
        with self._uow_factory() as uow:
            members = [(m.id, m.pan, m.name) for m in uow.members.list_all()]
            addresses = uow.member_addresses.by_member()
        births = {i: self._secrets.get(birth_date_key(i)) for i, _, _ in members}
        return [Person(i, pan, name, date.fromisoformat(births[i]) if births[i] else None, tuple(mailbox(a) for a in addresses.get(i, ())))
                for i, pan, name in members]

    def open_waiting(self, settled: Collection[tuple[str, str]] = (), done: Collection[str] = ()) -> list[OpenedMessage]:
        """Unprocessed emails with their files opened, in memory only.

        `settled` files, (message key, digest), are left out. A file in `done` came in another email before.
        """
        people = self._people()
        own = {a for p in people for a in p.addresses}
        try:
            headers = self._unprocessed()
            reasons = {h.key: distrust_reason(h, own) for h in headers}
            raw = self._mailbox.fetch([k for k, reason in reasons.items() if reason is None])
        except MailboxError as exc:
            raise MailboxUnavailable(str(exc)) from exc
        cams_password = self._secrets.get(CAMS_PASSWORD)
        seen = set(done)
        found = []
        for h in headers:
            if reasons[h.key] is not None:
                found.append(OpenedMessage(h, reasons[h.key], []))
                continue
            by_household = h.sent_from_here or mailbox(h.sender) in own
            addresses, subject = [mailbox(h.sender), *recipients(raw[h.key])], h.subject if by_household else ""
            attached = {hashlib.sha256(a.content).hexdigest(): a for a in attachments(raw[h.key])}
            files = []
            for digest, a in attached.items():
                if (h.key, digest) not in settled:
                    files.append(self._open(h, digest, a, people, addresses, subject, cams_password, digest in seen))
                    seen.add(digest)
            found.append(OpenedMessage(h, None if attached else "no PDF or CSV attached", files))
        return found

    @staticmethod
    def _open(h: MessageHeader, digest: str, a: Attachment, people, addresses, subject, cams_password, repeated) -> OpenedFile:
        def result(status, reason=None, kind=None, member_id=None, content=b""):
            return OpenedFile(h, digest, a.filename, status, reason, kind, member_id, content)

        if repeated:
            return result("duplicate", "the same file is in another email")
        try:
            opened = open_file(a.filename, a.content, people, cams_password)
        except CannotRead as exc:
            return result("waiting", str(exc))
        kind = file_kind(a.filename, opened.text)
        if kind is None:
            return result("waiting", "did not recognise this statement")
        member_id, unsure = find_member(opened, people, addresses, subject)
        reason = unsure or (None if kind in IMPORTABLE else "format not supported yet")
        return result("waiting" if reason else "ready", reason, kind, member_id, opened.content)

    def reopen(self, row, member_id: int) -> OpenedFile:
        """Fetch a file seen before again. Its email was trusted then, and cannot have changed."""
        try:
            raw = self._mailbox.fetch([row.message_key]).get(row.message_key)
        except MailboxError as exc:
            raise MailboxUnavailable(str(exc)) from exc
        same = [a for a in attachments(raw or b"") if hashlib.sha256(a.content).hexdigest() == row.digest]
        if not same:
            raise ConflictError("This email is no longer in the mailbox. Send the file again.")
        try:
            opened = open_file(same[0].filename, same[0].content, self._people(), self._secrets.get(CAMS_PASSWORD))
        except CannotRead as exc:
            raise ConflictError(f"This file cannot be opened: {exc}.") from exc
        header = MessageHeader(row.message_key, row.sender, row.subject, row.received_at, ())
        return OpenedFile(header, row.digest, row.filename, "ready", None, row.kind, member_id, opened.content)

    def identify(self) -> list[IdentifiedMessage]:
        """What each waiting file is and whose. Nothing is saved."""
        return [
            IdentifiedMessage(
                key=m.header.key, sender=m.header.sender, subject=m.header.subject, received_at=m.header.received_at,
                status="ignored" if m.reason else "read", reason=m.reason,
                files=[IdentifiedFile(filename=f.filename, kind=f.kind, member_id=f.member_id, status=f.status, reason=f.reason)
                       for f in m.files])
            for m in self.open_waiting()
        ]

    def unprocessed(self) -> list[MessageHeader]:
        try:
            return self._unprocessed()
        except MailboxError as exc:
            raise MailboxUnavailable(str(exc)) from exc
