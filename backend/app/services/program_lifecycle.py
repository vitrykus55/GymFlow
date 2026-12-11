from datetime import datetime, time, timedelta
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select, tuple_
from sqlalchemy.orm import Session

from app.models.planned_workout import PlannedWorkout
from app.models.program_assignment import ProgramAssignment
from app.models.program_occurrence import ProgramOccurrence
from app.models.user import User
from app.schemas.program_assignments import (
    AssignmentEdit,
    AssignmentPreview,
    AssignmentPreviewSlot,
    AssignmentResponse,
    OccurrenceOverrides,
    ShiftCommand,
)
from app.schemas.programs import CycleItemResponse, PreviewSlot, VersionCommand
from app.services import recurrence
from app.services.calendar_visibility import group_workout_visible
from app.services.program_assignments import AssignmentAccess, assignment_access
from app.services.program_scheduling import materialize_window, occurrence_rows, snapshot_items
from app.services.programs import ProgramError, check_version

LifecycleCommand = Literal["pause", "resume", "end"]


def _change_access(
    db: Session, actor: User, assignment_id: int, expected_version: int
) -> tuple[AssignmentAccess, datetime]:
    access, now = assignment_access(db, actor, assignment_id, write=True)
    if access.group is not None and access.group.archived_at is not None:
        raise ProgramError(409, "This group is archived.")
    if not access.manages_target:
        raise ProgramError(403, "You cannot manage this program assignment.")
    check_version(access.assignment.version, expected_version)
    if access.assignment.status == "ended":
        raise ProgramError(409, "This program assignment has ended.")
    return access, now


def _touch(assignment: ProgramAssignment, now: datetime) -> None:
    assignment.version += 1
    assignment.updated_at = now


def edit_assignment(
    db: Session, actor: User, assignment_id: int, request: AssignmentEdit
) -> AssignmentResponse:
    access, now = _change_access(db, actor, assignment_id, request.expected_version)
    assignment = access.assignment
    current_keys = {item.item_key for item in snapshot_items(assignment)}
    items = []
    for item in request.items:
        if item.item_key is not None and item.item_key not in current_keys:
            raise ProgramError(422, "Item key must identify an item in this assignment.")
        data = item.model_dump()
        data["item_key"] = item.item_key or uuid4()
        items.append(CycleItemResponse.model_validate(data).model_dump(mode="json"))
    if assignment.cycle_days != request.cycle_days:
        assignment.schedule_epoch += 1
    assignment.cycle_days = request.cycle_days
    assignment.snapshot_items = items
    assignment.name = request.name
    assignment.description = request.description
    return _save(db, access, now)


def shift_assignment(
    db: Session, actor: User, assignment_id: int, request: ShiftCommand
) -> AssignmentResponse:
    access, now = _change_access(db, actor, assignment_id, request.expected_version)
    anchor = access.assignment.anchor_date + timedelta(days=request.days)
    if not 1900 <= anchor.year <= 9990:
        raise ProgramError(422, "The shifted anchor is outside the supported date range.")
    access.assignment.anchor_date = anchor
    return _save(db, access, now)


def _end(assignment: ProgramAssignment, now: datetime) -> None:
    assignment.status = "ended"
    assignment.ended_at = now
    assignment.paused_at = None


def change_status(
    db: Session, actor: User, assignment_id: int, request: VersionCommand, command: LifecycleCommand
) -> AssignmentResponse:
    access, now = _change_access(db, actor, assignment_id, request.expected_version)
    assignment = access.assignment
    if command == "pause":
        if assignment.status != "active":
            raise ProgramError(409, "Only an active assignment can be paused.")
        assignment.status = "paused"
        assignment.paused_at = now
    elif command == "resume":
        if assignment.status != "paused":
            raise ProgramError(409, "Only a paused assignment can be resumed.")
        assignment.status = "active"
        assignment.paused_at = None
        assignment.generation_not_before = now
    else:
        _end(assignment, now)
    return _save(db, access, now, resuming=command == "resume")


def _save(
    db: Session, access: AssignmentAccess, now: datetime, *, resuming: bool = False
) -> AssignmentResponse:
    _touch(access.assignment, now)
    _reconcile(db, access.assignment, now, resuming=resuming)
    db.commit()
    return access.response()


def end_group_assignments(db: Session, group_id: int, now: datetime) -> None:
    """Called under the group's exclusive lock, inside the group archive transaction."""
    assignments = db.scalars(
        select(ProgramAssignment)
        .where(ProgramAssignment.group_id == group_id, ProgramAssignment.ended_at.is_(None))
        .order_by(ProgramAssignment.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for assignment in assignments:
        _end(assignment, now)
        _touch(assignment, now)
        _reconcile(db, assignment, now)


def _reconcile(
    db: Session, assignment: ProgramAssignment, now: datetime, *, resuming: bool = False
) -> None:
    items = {item.item_key: item for item in snapshot_items(assignment)}
    zone = ZoneInfo(assignment.time_zone)
    horizon_start, horizon_end = recurrence.local_horizon(now, zone, assignment.cycle_days)
    rows = db.execute(
        occurrence_rows(assignment.id).where(
            or_(
                and_(ProgramOccurrence.state == "scheduled", PlannedWorkout.starts_at > now),
                ProgramOccurrence.state == "hidden",
                and_(
                    ProgramOccurrence.state == "skipped",
                    ProgramOccurrence.nominal_date >= horizon_start - timedelta(days=367),
                ),
            )
        )
    )
    for occurrence, workout in rows:
        item = items.get(occurrence.item_key)
        if assignment.status == "ended":
            if occurrence.state != "skipped":
                occurrence.state = "retired"
        elif (
            item is None
            or occurrence.schedule_epoch != assignment.schedule_epoch
            or (resuming and occurrence.state == "hidden" and workout.starts_at < now)
        ):
            occurrence.state = "retired"
        else:
            slot = recurrence.nominal_slot(
                assignment.anchor_date, assignment.cycle_days, zone, item, occurrence.cycle_index
            )
            occurrence.nominal_date = slot.nominal_date
            occurrence.nominal_starts_at = slot.nominal_starts_at
            occurrence.nominal_ends_at = slot.nominal_ends_at
            if occurrence.state != "skipped":
                _reconcile_workout(occurrence, workout, slot)
                visible = assignment.status == "active" and (
                    occurrence.time_overridden
                    or (
                        horizon_start <= slot.nominal_date < horizon_end
                        and slot.nominal_starts_at >= max(now, assignment.generation_not_before)
                    )
                )
                occurrence.state = "scheduled" if visible else "hidden"
        if db.is_modified(workout):
            workout.updated_at = now
        if db.is_modified(occurrence):
            occurrence.updated_at = now
    db.flush()
    materialize_window(db, assignment, now)


def _reconcile_workout(
    occurrence: ProgramOccurrence, workout: PlannedWorkout, slot: recurrence.NominalSlot
) -> None:
    if not occurrence.time_overridden:
        workout.starts_at, workout.ends_at = slot.nominal_starts_at, slot.nominal_ends_at
    if not occurrence.title_overridden:
        workout.title = slot.title
    if not occurrence.description_overridden:
        workout.description = slot.description


def preview_assignment(
    db: Session, actor: User, assignment_id: int, cycles: int
) -> AssignmentPreview:
    access, now = assignment_access(db, actor, assignment_id)
    assignment = access.assignment
    zone = ZoneInfo(assignment.time_zone)
    today, horizon_end = recurrence.local_horizon(now, zone, assignment.cycle_days)
    start = max(today, assignment.anchor_date)
    end = start + timedelta(days=cycles * assignment.cycle_days)
    slots = recurrence.slots_between(
        assignment.anchor_date, assignment.cycle_days, zone, snapshot_items(assignment), start, end
    )
    keys = [(slot.item_key, slot.cycle_index) for slot in slots]
    visibility = (
        group_workout_visible(access.group.id, actor.id, now) if access.group is not None else None
    )
    materialized = occurrence_rows(assignment.id)
    if visibility is not None:
        # Keep the key of an inaccessible occurrence so it does not appear as a projection.
        materialized = (
            select(ProgramOccurrence, PlannedWorkout)
            .outerjoin(
                PlannedWorkout,
                and_(PlannedWorkout.occurrence_id == ProgramOccurrence.id, visibility),
            )
            .where(ProgramOccurrence.assignment_id == assignment.id)
        )
    materialized = materialized.where(
        ProgramOccurrence.schedule_epoch == assignment.schedule_epoch,
        tuple_(ProgramOccurrence.item_key, ProgramOccurrence.cycle_index).in_(keys),
    )
    rows = {
        (occurrence.item_key, occurrence.cycle_index): (occurrence, workout)
        for occurrence, workout in db.execute(materialized)
    }
    result = []
    for slot in slots:
        key = (slot.item_key, slot.cycle_index)
        record = rows.get(key)
        if record is not None:
            occurrence, workout = record
            if workout is not None:
                result.append(_record_preview(occurrence, workout, projected=slot))
        elif assignment.status != "ended" and slot.nominal_starts_at >= max(
            now, assignment.generation_not_before
        ):
            active = assignment.status == "active"
            result.append(
                AssignmentPreviewSlot(
                    **PreviewSlot.model_validate(slot, from_attributes=True).model_dump(),
                    schedule_epoch=assignment.schedule_epoch,
                    status="projected" if active else "hidden",
                    effective_starts_at=slot.nominal_starts_at if active else None,
                    effective_ends_at=slot.nominal_ends_at if active else None,
                )
            )
    starts_at = recurrence.wall_clock_start(today, time.min, zone)
    effective_end = today + timedelta(days=cycles * assignment.cycle_days)
    ends_at = recurrence.wall_clock_start(effective_end, time.min, zone)
    exceptions = (
        occurrence_rows(assignment.id)
        .where(
            ProgramOccurrence.time_overridden,
            ProgramOccurrence.state.in_(("scheduled", "hidden")),
            PlannedWorkout.starts_at >= starts_at,
            PlannedWorkout.starts_at < ends_at,
        )
        .order_by(PlannedWorkout.starts_at, PlannedWorkout.id)
        .limit(512)
    )
    if visibility is not None:
        exceptions = exceptions.where(visibility)
    result.extend(
        _record_preview(occurrence, workout)
        for occurrence, workout in db.execute(exceptions)
        if occurrence.schedule_epoch != assignment.schedule_epoch
        or (occurrence.item_key, occurrence.cycle_index) not in rows
    )
    result.sort(
        key=lambda slot: (slot.effective_starts_at or slot.nominal_starts_at, slot.cycle_index)
    )
    return AssignmentPreview(
        horizon_start=today,
        horizon_end_exclusive=horizon_end,
        preview_start=start,
        preview_end_exclusive=end,
        slots=result,
    )


def _record_preview(
    occurrence: ProgramOccurrence,
    workout: PlannedWorkout,
    *,
    projected: recurrence.NominalSlot | None = None,
) -> AssignmentPreviewSlot:
    # Skips keep their logical place after a shift even if their workout row is suppressed.
    nominal = projected if projected is not None and occurrence.state == "skipped" else occurrence
    visible = occurrence.state == "scheduled"
    return AssignmentPreviewSlot(
        schedule_epoch=occurrence.schedule_epoch,
        item_key=occurrence.item_key,
        cycle_index=occurrence.cycle_index,
        nominal_date=nominal.nominal_date,
        nominal_starts_at=nominal.nominal_starts_at,
        nominal_ends_at=nominal.nominal_ends_at,
        title=workout.title,
        description=workout.description,
        status=occurrence.state,
        workout_id=workout.id,
        effective_starts_at=workout.starts_at if visible else None,
        effective_ends_at=workout.ends_at if visible else None,
        overrides=OccurrenceOverrides(
            time=occurrence.time_overridden,
            title=occurrence.title_overridden,
            description=occurrence.description_overridden,
        ),
    )
