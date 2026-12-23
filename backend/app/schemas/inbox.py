import re
from datetime import date, datetime
from typing import Literal, Optional

from app.schemas.responses.imports import ParsedTransactionPreview
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator


def _email_address(v: str) -> str:
    v = v.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        raise ValueError("this is not an email address")
    return v


class InboxSettingsUpdate(BaseModel):
    """Anything left out keeps its saved value. Error messages must not repeat what was sent."""
    address: Optional[str] = None
    app_password: Optional[SecretStr] = None
    cams_password: Optional[SecretStr] = None
    birth_dates: dict[int, date] = {}       # member ID -> date, for statement passwords
    member_addresses: dict[int, list[str]] = {}     # replaces the list of each member given

    @field_validator("address")
    @classmethod
    def _address(cls, v):
        return v if v is None else _email_address(v)

    @field_validator("member_addresses")
    @classmethod
    def _member_addresses(cls, v):
        return {member: list(dict.fromkeys(_email_address(a) for a in group)) for member, group in v.items()}

    @field_validator("app_password")
    @classmethod
    def _app_password(cls, v):
        if v is None:
            return v
        letters = re.sub(r"\s", "", v.get_secret_value()).lower()
        if not re.fullmatch(r"[a-z]{16}", letters):
            raise ValueError("a Google app password is 16 letters; do not enter your normal password")
        return SecretStr(letters)

    @field_validator("birth_dates")
    @classmethod
    def _birth_dates(cls, v):
        if any(not date(1900, 1, 1) <= day < date.today() for day in v.values()):
            raise ValueError("a birth date must be in the past")
        return v


class InboxSettingsResponse(BaseModel):
    address: Optional[str] = None
    app_password_set: bool
    cams_password_set: bool
    members_with_birth_date: list[int]
    member_addresses: dict[int, list[str]]


class ConnectionTestResponse(BaseModel):
    ok: bool
    reason: Optional[str] = None
    unprocessed: Optional[int] = None


class InboxMessageHeader(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    sender: str
    subject: str
    received_at: Optional[datetime] = None
    dkim_domains: list[str]


class IdentifiedFile(BaseModel):
    filename: str
    kind: Optional[str] = None
    member_id: Optional[int] = None
    status: Literal["ready", "waiting", "duplicate"]
    reason: Optional[str] = None


class IdentifiedMessage(BaseModel):
    """`ignored` emails were not opened, or had nothing to read."""
    key: str
    sender: str
    subject: str
    received_at: Optional[datetime] = None
    status: Literal["read", "ignored"]
    reason: Optional[str] = None
    files: list[IdentifiedFile] = []


class CheckedFile(BaseModel):
    """What became of a file, or in a dry run would. `matched` means everything in it was already in the tracker.

    `reasons` says why a file waits; on a saved or matched file, what else it showed, such as demat units that differ."""
    model_config = ConfigDict(from_attributes=True)

    id: Optional[int] = None
    filename: str
    sender: str
    subject: str
    received_at: Optional[datetime] = None
    kind: Optional[str] = None
    member_id: Optional[int] = None
    status: Literal["saved", "matched", "waiting", "duplicate", "dismissed"]
    reasons: list[str] = []
    added: int = 0
    matched: int = 0
    batch_id: Optional[int] = None
    new: list[ParsedTransactionPreview] = []        # only in the answer to a check


class CheckResponse(BaseModel):
    dry_run: bool
    files: list[CheckedFile]
    ignored: int        # emails from others, or without a statement


class JobStatus(BaseModel):
    last_ok: Optional[datetime] = None
    last_error: Optional[str] = None


class StatementJobStatus(JobStatus):
    next: datetime


class ScheduleStatus(BaseModel):
    enabled: bool          # INBOX_SYNC_ENABLED: the server runs the jobs by itself
    prices: JobStatus
    statements: StatementJobStatus
    backup: JobStatus      # to Google Drive


class ReminderLater(BaseModel):
    member_id: int
    kind: str


class ReminderHidden(BaseModel):
    hidden_until: date


class MissingStatement(BaseModel):
    member_id: int
    kind: str
    last_received: datetime
