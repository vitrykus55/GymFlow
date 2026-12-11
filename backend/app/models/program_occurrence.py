from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ProgramOccurrence(Base):
    """Durable identity and exception state for one repetition of one snapshot item."""

    __tablename__ = "program_occurrences"
    __table_args__ = (
        UniqueConstraint(
            "assignment_id",
            "schedule_epoch",
            "item_key",
            "cycle_index",
            name="uq_program_occurrences_identity",
        ),
        CheckConstraint(
            "schedule_epoch >= 1 AND cycle_index >= 0",
            name="ck_program_occurrences_identity_bounds",
        ),
        CheckConstraint(
            "nominal_ends_at > nominal_starts_at", name="ck_program_occurrences_nominal_interval"
        ),
        CheckConstraint(
            "state IN ('scheduled', 'hidden', 'skipped', 'retired')",
            name="ck_program_occurrences_state",
        ),
        Index(
            "ix_program_occurrences_assignment_state_nominal_date",
            "assignment_id",
            "state",
            "nominal_date",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(
        ForeignKey(
            "program_assignments.id",
            name="program_occurrences_assignment_id_fkey",
            ondelete="CASCADE",
        )
    )
    schedule_epoch: Mapped[int]
    item_key: Mapped[UUID]
    cycle_index: Mapped[int]
    nominal_date: Mapped[date] = mapped_column(Date)
    nominal_starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    nominal_ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(9), default="scheduled", server_default="scheduled")
    time_overridden: Mapped[bool] = mapped_column(default=False, server_default=false())
    title_overridden: Mapped[bool] = mapped_column(default=False, server_default=false())
    description_overridden: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
