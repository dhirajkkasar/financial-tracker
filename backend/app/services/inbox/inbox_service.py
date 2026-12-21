"""InboxService — settings for the statements mailbox, and what is waiting in it."""
from __future__ import annotations

import hashlib
from datetime import date

from app.middleware.error_handler import AppError, ValidationError
from app.repositories.unit_of_work import IUnitOfWorkFactory
from app.schemas.inbox import (
    ConnectionTestResponse, IdentifiedFile, IdentifiedMessage, InboxSettingsResponse, InboxSettingsUpdate,
)
from app.services.inbox.identify import IMPORTABLE, CannotRead, Person, file_kind, find_member, open_file
from app.services.inbox.mailbox import ADDRESS, APP_PASSWORD, IMailbox, MailboxError, MessageHeader
from app.services.inbox.message import Attachment, attachments, distrust_reason, recipients
from app.services.inbox.secret_store import ISecretStore

CAMS_PASSWORD = "cams_password"


def birth_date_key(member_id: int) -> str:
    return f"birth_date:{member_id}"


class MailboxUnavailable(AppError):
    status_code = 502
    code = "MAILBOX_UNAVAILABLE"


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
        return [Person(i, pan, name, date.fromisoformat(births[i]) if births[i] else None, tuple(addresses.get(i, ())))
                for i, pan, name in members]

    def identify(self) -> list[IdentifiedMessage]:
        """What each waiting file is and whose. Files are opened in memory; nothing is saved."""
        people = self._people()
        own = {a for p in people for a in p.addresses}
        try:
            headers = self._unprocessed()
            reasons = {h.key: distrust_reason(h, own) for h in headers}
            raw = self._mailbox.fetch([k for k, reason in reasons.items() if reason is None])
        except MailboxError as exc:
            raise MailboxUnavailable(str(exc)) from exc
        cams_password = self._secrets.get(CAMS_PASSWORD)
        seen: set[str] = set()
        found = []
        for h in headers:
            files, reason = [], reasons[h.key]
            if reason is None:
                addresses = [h.sender.lower(), *recipients(raw[h.key])]
                by_household = h.sent_from_here or h.sender.lower() in own
                subject = h.subject if by_household else ""
                files = [self._identify_file(a, people, addresses, subject, cams_password, seen) for a in attachments(raw[h.key])]
                reason = None if files else "no PDF or CSV attached"
            found.append(IdentifiedMessage(key=h.key, sender=h.sender, subject=h.subject, received_at=h.received_at,
                                           status="read" if files else "ignored", reason=reason, files=files))
        return found

    @staticmethod
    def _identify_file(a: Attachment, people, addresses, subject, cams_password, seen: set[str]) -> IdentifiedFile:
        def result(status, reason=None, kind=None, member_id=None):
            return IdentifiedFile(filename=a.filename, status=status, reason=reason, kind=kind, member_id=member_id)

        digest = hashlib.sha256(a.content).hexdigest()
        if digest in seen:
            return result("duplicate", "the same file is in another email")
        seen.add(digest)
        try:
            opened = open_file(a.filename, a.content, people, cams_password)
        except CannotRead as exc:
            return result("waiting", str(exc))
        kind = file_kind(a.filename, opened.text)
        if kind is None:
            return result("waiting", "did not recognise this statement")
        member_id, unsure = find_member(opened, people, addresses, subject)
        reason = unsure or (None if kind in IMPORTABLE else "format not supported yet")
        return result("waiting" if reason else "ready", reason, kind, member_id)

    def unprocessed(self) -> list[MessageHeader]:
        try:
            return self._unprocessed()
        except MailboxError as exc:
            raise MailboxUnavailable(str(exc)) from exc
