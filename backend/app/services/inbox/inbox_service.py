"""InboxService — settings for the statements mailbox, and what is waiting in it."""
from __future__ import annotations

from app.middleware.error_handler import AppError, ValidationError
from app.repositories.unit_of_work import IUnitOfWorkFactory
from app.schemas.inbox import ConnectionTestResponse, InboxSettingsResponse, InboxSettingsUpdate
from app.services.inbox.mailbox import ADDRESS, APP_PASSWORD, IMailbox, MailboxError, MessageHeader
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
        )

    def save_settings(self, body: InboxSettingsUpdate) -> InboxSettingsResponse:
        """Store what was given; anything left out keeps its saved value."""
        unknown = sorted(set(body.birth_dates) - set(self._member_ids()))
        if unknown:
            raise ValidationError(f"There is no member with ID {unknown[0]}.")
        values = {birth_date_key(i): day.isoformat() for i, day in body.birth_dates.items()}
        if body.address:
            values[ADDRESS] = body.address
        if body.app_password:
            values[APP_PASSWORD] = body.app_password.get_secret_value()
        if body.cams_password:
            values[CAMS_PASSWORD] = body.cams_password.get_secret_value()
        for name, value in values.items():
            self._secrets.set(name, value)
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

    def unprocessed(self) -> list[MessageHeader]:
        try:
            return self._unprocessed()
        except MailboxError as exc:
            raise MailboxUnavailable(str(exc)) from exc
