from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ProgramAssignment(Base):
    __tablename__ = "program_assignments"
    __table_args__ = (
        CheckConstraint(
            "(personal_user_id IS NULL) <> (group_id IS NULL)",
            name="ck_program_assignments_one_target",
        ),
        CheckConstraint(
            "personal_user_id IS NULL OR personal_user_id = assigned_by_user_id",
            name="ck_program_assignments_personal_assigner",
        ),
        CheckConstraint("cycle_days BETWEEN 1 AND 366", name="ck_program_assignments_cycle_days"),
        CheckConstraint(
            "version >= 1 AND source_version >= 1 AND schedule_epoch >= 1",
            name="ck_program_assignments_versions",
        ),
        CheckConstraint(
            "CASE WHEN jsonb_typeof(snapshot_items) = 'array' "
            "THEN jsonb_array_length(snapshot_items) BETWEEN 1 AND 128 ELSE false END",
            name="ck_program_assignments_snapshot_items",
        ),
        CheckConstraint(
            "status IN ('active', 'paused', 'ended') "
            "AND (status = 'paused') = (paused_at IS NOT NULL) "
            "AND (status = 'ended') = (ended_at IS NOT NULL)",
            name="ck_program_assignments_lifecycle",
        ),
        Index(
            "uq_program_assignments_ongoing_personal",
            "personal_user_id",
            "source_program_id",
            unique=True,
            postgresql_where=text("personal_user_id IS NOT NULL AND status <> 'ended'"),
        ),
        Index(
            "uq_program_assignments_ongoing_group",
            "group_id",
            "source_program_id",
            unique=True,
            postgresql_where=text("group_id IS NOT NULL AND status <> 'ended'"),
        ),
        Index("ix_program_assignments_personal_id", "personal_user_id", "id"),
        Index("ix_program_assignments_group_id", "group_id", "id"),
        Index("ix_program_assignments_active_id", "id", postgresql_where=text("status = 'active'")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    assigned_by_user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id", name="program_assignments_assigned_by_user_id_fkey", ondelete="RESTRICT"
        )
    )
    personal_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="program_assignments_personal_user_id_fkey", ondelete="RESTRICT"
        ),
        nullable=True,
    )
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "coaching_groups.id", name="program_assignments_group_id_fkey", ondelete="RESTRICT"
        ),
        nullable=True,
    )
    source_program_id: Mapped[int] = mapped_column(
        ForeignKey(
            "workout_programs.id",
            name="program_assignments_source_program_id_fkey",
            ondelete="RESTRICT",
        )
    )
    source_version: Mapped[int]
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    cycle_days: Mapped[int]
    snapshot_items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    anchor_date: Mapped[date] = mapped_column(Date)
    time_zone: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(6), default="active", server_default="active")
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    schedule_epoch: Mapped[int] = mapped_column(default=1, server_default="1")
    activated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    generation_not_before: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
