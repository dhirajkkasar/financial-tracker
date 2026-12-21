import re
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, SecretStr, field_validator


class InboxSettingsUpdate(BaseModel):
    """Anything left out keeps its saved value. Error messages must not repeat what was sent."""
    address: Optional[str] = None
    app_password: Optional[SecretStr] = None
    cams_password: Optional[SecretStr] = None
    birth_dates: dict[int, date] = {}       # member ID -> date, for statement passwords

    @field_validator("address")
    @classmethod
    def _address(cls, v):
        if v is None:
            return v
        v = v.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("this is not an email address")
        return v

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
