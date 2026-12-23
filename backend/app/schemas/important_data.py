from datetime import datetime
from typing import Optional, Dict, Any
from pydantic import BaseModel, ConfigDict, field_validator
import json
from app.models.important_data import ImportantDataCategory


def _named(label: Optional[str]) -> str:
    if not label or not label.strip():
        raise ValueError("a card needs a name")
    return label.strip()


class ImportantDataCreate(BaseModel):
    category: ImportantDataCategory
    label: str
    member_id: Optional[int] = None     # None: shared by the household
    fields: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None

    _label = field_validator("label")(_named)


class ImportantDataUpdate(BaseModel):
    """Only what is sent changes: null empties the notes and fields, and makes the card shared."""
    category: Optional[ImportantDataCategory] = None
    label: Optional[str] = None
    member_id: Optional[int] = None
    fields: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None

    _label = field_validator("label")(_named)

    @field_validator("category")
    @classmethod
    def _has_category(cls, value):
        if value is None:
            raise ValueError("a card needs a category")
        return value


class ImportantDataResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    member_id: Optional[int] = None
    category: ImportantDataCategory
    label: str
    fields: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None
    created_at: datetime

    @classmethod
    def from_orm_convert(cls, obj) -> "ImportantDataResponse":
        fields = None
        if obj.fields_json:
            try:
                fields = json.loads(obj.fields_json)
            except Exception:
                fields = None
        return cls(
            id=obj.id,
            member_id=obj.member_id,
            category=obj.category,
            label=obj.label,
            fields=fields,
            notes=obj.notes,
            created_at=obj.created_at,
        )


class MissingCardResponse(BaseModel):
    """A holding that none of the member's cards mention, and the kind of card to add for it."""
    model_config = ConfigDict(from_attributes=True)

    member_id: Optional[int] = None
    category: ImportantDataCategory
    holding: str
