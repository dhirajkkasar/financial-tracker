"""An email address of a member: files sent from it are accepted, and it hints at whose they are."""
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class MemberAddress(Base):
    __tablename__ = "member_addresses"

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), nullable=False, index=True)
    address: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
