from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.program_occurrence import ProgramOccurrence


class PlannedWorkout(Base):
    __tablename__ = "planned_workouts"

    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ck_planned_workouts_interval"),
        UniqueConstraint("occurrence_id", name="uq_planned_workouts_occurrence_id"),
        Index("ix_planned_workouts_creator_starts_at", "created_by_user_id", "starts_at"),
        Index(
            "ix_planned_workouts_generated_starts_at",
            "starts_at",
            postgresql_where=text("occurrence_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", name="planned_workouts_created_by_user_id_fkey", ondelete="CASCADE"),
        nullable=False,
    )
    occurrence_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "program_occurrences.id", name="planned_workouts_occurrence_id_fkey", ondelete="CASCADE"
        ),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    occurrence: Mapped[ProgramOccurrence | None] = relationship()
