from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class GroupMessage(Base):
    __tablename__ = "group_messages"
    __table_args__ = (
        CheckConstraint(
            "char_length(body) BETWEEN 1 AND 4000", name="ck_group_messages_body_length"
        ),
        Index("ix_group_messages_group_id_id", "group_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("coaching_groups.id", name="group_messages_group_id_fkey", ondelete="CASCADE")
    )
    author_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="group_messages_author_id_fkey", ondelete="RESTRICT")
    )
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    author: Mapped[User] = relationship()
