from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.itr_return import ItrReturn


class ItrReturnRepository:
    """Persistence for per-member, per-AY ITR returns."""

    def __init__(self, db: Session):
        self.db = db

    def get(self, return_id: int) -> Optional[ItrReturn]:
        return self.db.query(ItrReturn).filter(ItrReturn.id == return_id).first()

    def get_by_member_ay(self, member_id: int, ay_label: str) -> Optional[ItrReturn]:
        """The year's latest return: a revision when there is one."""
        return self.db.query(ItrReturn).filter(
            ItrReturn.member_id == member_id,
            ItrReturn.ay_label == ay_label,
        ).order_by(ItrReturn.revision.desc()).first()

    def list_by_member(self, member_id: int) -> list[ItrReturn]:
        return self.db.query(ItrReturn).filter(
            ItrReturn.member_id == member_id,
        ).order_by(ItrReturn.ay_label, ItrReturn.revision).all()

    def get_or_create(self, member_id: int, fy_label: str, ay_label: str) -> ItrReturn:
        existing = self.get_by_member_ay(member_id, ay_label)
        if existing is not None:
            return existing
        record = ItrReturn(member_id=member_id, fy_label=fy_label, ay_label=ay_label)
        self.db.add(record)
        self.db.flush()
        self.db.refresh(record)
        return record

    def add_revision(self, first: ItrReturn) -> ItrReturn:
        record = ItrReturn(member_id=first.member_id, fy_label=first.fy_label, ay_label=first.ay_label,
                           form_type=first.form_type, revision=first.revision + 1)
        self.db.add(record)
        self.db.flush()
        self.db.refresh(record)
        return record

    def save_input(self, return_id: int, input_json: str) -> ItrReturn:
        record = self.get(return_id)
        if record is None:
            raise ValueError(f"ITR return {return_id} not found")
        record.input_json = input_json
        record.status = "draft"         # a file made earlier no longer matches
        record.updated_at = datetime.utcnow()
        self.db.flush()
        self.db.refresh(record)
        return record

    def save_draft(
        self, return_id: int, draft_json: str, form_type: Optional[str] = None
    ) -> ItrReturn:
        record = self.get(return_id)
        if record is None:
            raise ValueError(f"ITR return {return_id} not found")
        if record.draft_json != draft_json:
            record.status = "draft"
        record.draft_json = draft_json
        if form_type:
            record.form_type = form_type
        record.updated_at = datetime.utcnow()
        self.db.flush()
        self.db.refresh(record)
        return record

    def save_filed(
        self, return_id: int, input_json: str, output_json: str, form_type: str
    ) -> ItrReturn:
        """Store an officially filed return; from here on it is read-only."""
        record = self.get(return_id)
        if record is None:
            raise ValueError(f"ITR return {return_id} not found")
        record.input_json = input_json
        record.output_json = output_json
        record.form_type = form_type
        record.draft_json = None
        record.schema_version = None
        record.status = "filed"
        record.updated_at = datetime.utcnow()
        self.db.flush()
        self.db.refresh(record)
        return record

    def filed_through(self, member_id: int) -> Optional[str]:
        """The latest FY with an imported filed return: losses up to it are settled."""
        return max(
            (r.fy_label for r in self.list_by_member(member_id) if r.status == "filed"),
            default=None,
        )

    def save_output(
        self, return_id: int, output_json: str, schema_version: Optional[str] = None
    ) -> ItrReturn:
        record = self.get(return_id)
        if record is None:
            raise ValueError(f"ITR return {return_id} not found")
        record.output_json = output_json
        record.schema_version = schema_version
        record.status = "generated"
        record.generated_at = datetime.utcnow()
        record.updated_at = datetime.utcnow()
        self.db.flush()
        self.db.refresh(record)
        return record
