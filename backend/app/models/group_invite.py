from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Enum, ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.coaching_group import CoachingGroup
    from app.models.user import User


class GroupInviteState(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    REVOKED = "revoked"
    EXPIRED = "expired"


class GroupInvite(Base):
    __tablename__ = "group_invites"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'accepted', 'declined', 'revoked', 'expired')",
            name="ck_group_invites_state",
        ),
        CheckConstraint(
            "expires_at > created_at AND (resolved_at IS NULL OR resolved_at >= created_at)",
            name="ck_group_invites_timestamps",
        ),
        CheckConstraint(
            "(state = 'pending') = (resolved_at IS NULL)", name="ck_group_invites_resolution"
        ),
        Index(
            "uq_group_invites_pending_group_recipient",
            "group_id",
            "recipient_id",
            unique=True,
            postgresql_where=text("state = 'pending'"),
        ),
        Index("ix_group_invites_group_id", "group_id", "id"),
        Index("ix_group_invites_recipient_id", "recipient_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("coaching_groups.id", name="group_invites_group_id_fkey", ondelete="CASCADE")
    )
    sender_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="group_invites_sender_id_fkey", ondelete="RESTRICT")
    )
    recipient_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="group_invites_recipient_id_fkey", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state: Mapped[GroupInviteState] = mapped_column(
        Enum(
            GroupInviteState,
            values_callable=lambda enum: [item.value for item in enum],
            native_enum=False,
        ),
        server_default=text("'pending'"),
    )

    group: Mapped[CoachingGroup] = relationship()
    sender: Mapped[User] = relationship(foreign_keys=[sender_id])
    recipient: Mapped[User] = relationship(foreign_keys=[recipient_id])
