from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Select, select, tuple_
from sqlalchemy.orm import Session

from app.models.planned_workout import PlannedWorkout
from app.models.program_assignment import ProgramAssignment
from app.models.program_occurrence import ProgramOccurrence
from app.schemas.programs import CycleItemResponse
from app.services import recurrence

LATE_START_GRACE = timedelta(minutes=2)


def snapshot_items(assignment: ProgramAssignment) -> list[CycleItemResponse]:
    return [CycleItemResponse.model_validate(item) for item in assignment.snapshot_items]


def occurrence_rows(assignment_id: int) -> Select[tuple[ProgramOccurrence, PlannedWorkout]]:
    return (
        select(ProgramOccurrence, PlannedWorkout)
        .join(PlannedWorkout, PlannedWorkout.occurrence_id == ProgramOccurrence.id)
        .where(ProgramOccurrence.assignment_id == assignment_id)
    )


def materialize_window(
    db: Session, assignment: ProgramAssignment, now: datetime, *, allow_late_starts: bool = False
) -> int:
    """Create missing slots atomically. Caller owns the transaction and assignment lock."""
    if assignment.status != "active":
        return 0
    zone = ZoneInfo(assignment.time_zone)
    start, end = recurrence.local_horizon(now, zone, assignment.cycle_days)
    earliest_start = now
    if allow_late_starts:
        # A schedule edit or shift can move a slot into the past. Keep that change forward-only.
        earliest_start = max(now - LATE_START_GRACE, assignment.updated_at)
    cutoff = max(earliest_start, assignment.generation_not_before)
    slots = [
        slot
        for slot in recurrence.slots_between(
            assignment.anchor_date,
            assignment.cycle_days,
            zone,
            snapshot_items(assignment),
            start,
            end,
        )
        if slot.nominal_starts_at >= cutoff
    ]
    if not slots:
        return 0

    logical_keys = tuple_(ProgramOccurrence.item_key, ProgramOccurrence.cycle_index)
    existing = {
        (occurrence.item_key, occurrence.cycle_index): occurrence
        for occurrence in db.scalars(
            select(ProgramOccurrence).where(
                ProgramOccurrence.assignment_id == assignment.id,
                ProgramOccurrence.schedule_epoch == assignment.schedule_epoch,
                logical_keys.in_([(slot.item_key, slot.cycle_index) for slot in slots]),
            )
        )
    }
    count = 0
    for slot in slots:
        occurrence = existing.get((slot.item_key, slot.cycle_index))
        if occurrence is None:
            db.add(_new_workout(assignment, slot, now))
            count += 1
        elif occurrence.state == "hidden" and not occurrence.time_overridden:
            occurrence.state = "scheduled"
            occurrence.updated_at = now

    db.flush()
    return count


def _new_workout(
    assignment: ProgramAssignment, slot: recurrence.NominalSlot, now: datetime
) -> PlannedWorkout:
    occurrence = ProgramOccurrence(
        assignment_id=assignment.id,
        schedule_epoch=assignment.schedule_epoch,
        item_key=slot.item_key,
        cycle_index=slot.cycle_index,
        nominal_date=slot.nominal_date,
        nominal_starts_at=slot.nominal_starts_at,
        nominal_ends_at=slot.nominal_ends_at,
        created_at=now,
        updated_at=now,
    )
    return PlannedWorkout(
        occurrence=occurrence,
        created_by_user_id=assignment.assigned_by_user_id,
        title=slot.title,
        description=slot.description,
        starts_at=slot.nominal_starts_at,
        ends_at=slot.nominal_ends_at,
        created_at=now,
        updated_at=now,
    )
