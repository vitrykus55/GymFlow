from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.public_codes import GROUP_CODE_PATTERN, PUBLIC_CODE_LENGTH, new_group_code
from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class GroupFormat(StrEnum):
    INDIVIDUAL = "individual"
    GROUP = "group"


GROUP_CODE_UNIQUE = "uq_coaching_groups_public_code"


class CoachingGroup(Base):
    __tablename__ = "coaching_groups"
    __table_args__ = (
        UniqueConstraint("public_code", name=GROUP_CODE_UNIQUE),
        CheckConstraint(f"public_code ~ '{GROUP_CODE_PATTERN}'", name="ck_coaching_groups_code"),
        CheckConstraint("format IN ('individual', 'group')", name="ck_coaching_groups_format"),
        Index(
            "ix_coaching_groups_discovery_owner_id",
            "owner_id",
            "id",
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    public_code: Mapped[str] = mapped_column(
        String(PUBLIC_CODE_LENGTH),
        default=new_group_code,
        server_default=text("'grp_' || replace(gen_random_uuid()::text, '-', '')"),
    )
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    format: Mapped[GroupFormat] = mapped_column(
        Enum(
            GroupFormat,
            values_callable=lambda enum: [item.value for item in enum],
            native_enum=False,
        )
    )
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="coaching_groups_owner_id_fkey", ondelete="RESTRICT")
    )
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    owner: Mapped[User] = relationship()


class GroupMembership(Base):
    """One participation interval. The group's owner_id determines ownership."""

    __tablename__ = "group_memberships"
    __table_args__ = (
        CheckConstraint("left_at >= joined_at", name="ck_group_memberships_interval"),
        Index(
            "uq_group_memberships_active_group_user",
            "group_id",
            "user_id",
            unique=True,
            postgresql_where=text("left_at IS NULL"),
        ),
        Index(
            "ix_group_memberships_active_user_group",
            "user_id",
            "group_id",
            postgresql_where=text("left_at IS NULL"),
        ),
        Index(
            "ix_group_memberships_user_group_joined_at",
            "user_id",
            "group_id",
            "joined_at",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("coaching_groups.id", name="group_memberships_group_id_fkey", ondelete="CASCADE")
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="group_memberships_user_id_fkey", ondelete="RESTRICT")
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_manager: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))

    user: Mapped[User] = relationship()
