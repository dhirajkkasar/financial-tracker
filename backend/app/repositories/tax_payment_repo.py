from typing import Optional

from sqlalchemy.orm import Session

from app.models.tax_payment import TaxPayment


class TaxPaymentRepository:
    def __init__(self, db: Session):
        self.db = db

    def list(self, member_id: int, fy_label: str) -> list[TaxPayment]:
        """Undated ones (TDS through the year) first, then by date."""
        rows = self.db.query(TaxPayment).filter_by(member_id=member_id, fy_label=fy_label).order_by(TaxPayment.id).all()
        return sorted(rows, key=lambda p: (p.paid_on is not None, p.paid_on))

    def get(self, payment_id: int) -> Optional[TaxPayment]:
        return self.db.get(TaxPayment, payment_id)

    def create(self, **kwargs) -> TaxPayment:
        row = TaxPayment(**kwargs)
        self.db.add(row)
        self.db.flush()
        return row

    def delete(self, row: TaxPayment) -> None:
        self.db.delete(row)
        self.db.flush()
