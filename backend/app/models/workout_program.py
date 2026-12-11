from __future__ import annotations

from datetime import datetime, time
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class WorkoutProgram(Base):
    __tablename__ = "workout_programs"
    __table_args__ = (
        UniqueConstraint("public_code", name="uq_workout_programs_public_code"),
        CheckConstraint(
            "public_code ~ '^prg_[0-9a-f]{32}$'", name="ck_workout_programs_public_code"
        ),
        CheckConstraint("cycle_days BETWEEN 1 AND 366", name="ck_workout_programs_cycle_days"),
        CheckConstraint("version >= 1", name="ck_workout_programs_version"),
        Index("ix_workout_programs_owner_id_id", "owner_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="workout_programs_owner_id_fkey", ondelete="RESTRICT")
    )
    public_code: Mapped[str] = mapped_column(String(36))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    cycle_days: Mapped[int]
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    items: Mapped[list[WorkoutProgramItem]] = relationship(
        order_by=lambda: (WorkoutProgramItem.position, WorkoutProgramItem.id),
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class WorkoutProgramItem(Base):
    __tablename__ = "workout_program_items"
    __table_args__ = (
        UniqueConstraint("item_key", name="uq_workout_program_items_item_key"),
        CheckConstraint("day BETWEEN 1 AND 366", name="ck_workout_program_items_day"),
        CheckConstraint(
            "duration_minutes BETWEEN 1 AND 1440",
            name="ck_workout_program_items_duration",
        ),
        CheckConstraint("position BETWEEN 0 AND 127", name="ck_workout_program_items_position"),
        Index("ix_workout_program_items_program_position", "program_id", "position"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    program_id: Mapped[int] = mapped_column(
        ForeignKey(
            "workout_programs.id", name="workout_program_items_program_id_fkey", ondelete="CASCADE"
        )
    )
    item_key: Mapped[UUID] = mapped_column(default=uuid4)
    position: Mapped[int]
    day: Mapped[int]
    local_start: Mapped[time] = mapped_column(Time())
    duration_minutes: Mapped[int]
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
