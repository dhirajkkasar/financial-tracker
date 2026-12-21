from sqlalchemy.orm import Session

from app.models.member_address import MemberAddress


class MemberAddressRepository:
    def __init__(self, db: Session):
        self.db = db

    def by_member(self) -> dict[int, list[str]]:
        found: dict[int, list[str]] = {}
        for row in self.db.query(MemberAddress).order_by(MemberAddress.id):
            found.setdefault(row.member_id, []).append(row.address)
        return found

    def replace(self, addresses: dict[int, list[str]]) -> None:
        """Set the full list of addresses for each member given."""
        self.db.query(MemberAddress).filter(MemberAddress.member_id.in_(addresses)).delete()
        self.db.add_all(MemberAddress(member_id=m, address=a) for m, group in addresses.items() for a in group)
        self.db.flush()
