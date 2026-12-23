from sqlalchemy.orm import Session

from app.models.allocation_plan import AllocationPlan

_COLUMNS = {"EQUITY": "equity_pct", "DEBT": "debt_pct", "GOLD": "gold_pct"}
DEFAULT_BAND = 5


class AllocationPlanRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self) -> tuple[dict[str, int], int]:
        """(targets that are set, range in points)"""
        row = self.db.query(AllocationPlan).first()
        if row is None:
            return {}, DEFAULT_BAND
        targets = {cls: getattr(row, column) for cls, column in _COLUMNS.items()}
        return {cls: t for cls, t in targets.items() if t is not None}, row.band_pts

    def save(self, targets: dict[str, int], band: int) -> None:
        row = self.db.query(AllocationPlan).first()
        if row is None:
            row = AllocationPlan()
            self.db.add(row)
        for cls, column in _COLUMNS.items():
            setattr(row, column, targets.get(cls))
        row.band_pts = band
        self.db.flush()
