from sqlalchemy.orm import Session

from app.models.income_item import IncomeItem


class IncomeItemRepository:
    def __init__(self, db: Session):
        self.db = db

    def list_by_member(self, member_id: int) -> list[IncomeItem]:
        return self.db.query(IncomeItem).filter_by(member_id=member_id).all()

    def replace_year(self, member_id: int, fy_label: str, amounts: dict[str, int]) -> None:
        """``amounts`` are paise per kind; an empty dict clears the year."""
        for row in self.db.query(IncomeItem).filter_by(member_id=member_id, fy_label=fy_label):
            self.db.delete(row)
        self.db.flush()
        self.db.add_all(IncomeItem(member_id=member_id, fy_label=fy_label, kind=k, amount_inr=a) for k, a in amounts.items())
        self.db.flush()
