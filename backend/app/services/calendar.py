from datetime import datetime

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.coaching_group import CoachingGroup, GroupMembership
from app.models.planned_workout import PlannedWorkout
from app.models.program_assignment import ProgramAssignment
from app.models.program_occurrence import ProgramOccurrence
from app.models.user import User
from app.schemas.calendar import (
    CreatePlannedWorkoutRequest,
    OccurrenceOverrides,
    PlannedWorkoutEvent,
    PlannedWorkoutResponse,
    UpdatePlannedWorkoutRequest,
    WorkoutProgramProvenance,
)
from app.services import groups, recurrence
from app.services.calendar_visibility import group_workout_visible
from app.services.program_assignments import group_can_manage, lock_assignment


class PlannedWorkoutNotFoundError(Exception):
    pass


class PlannedWorkoutForbiddenError(Exception):
    pass


class InvalidWorkoutIntervalError(ValueError):
    pass


type CalendarRow = tuple[
    PlannedWorkout,
    ProgramOccurrence | None,
    ProgramAssignment | None,
    CoachingGroup | None,
    GroupMembership | None,
]


def _validate_interval(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise InvalidWorkoutIntervalError("ends_at must be after starts_at.")


def _visible_workouts(actor: User, now: datetime) -> Select[CalendarRow]:
    return (
        select(PlannedWorkout, ProgramOccurrence, ProgramAssignment, CoachingGroup, GroupMembership)
        .outerjoin(ProgramOccurrence, PlannedWorkout.occurrence_id == ProgramOccurrence.id)
        .outerjoin(ProgramAssignment, ProgramOccurrence.assignment_id == ProgramAssignment.id)
        .outerjoin(CoachingGroup, ProgramAssignment.group_id == CoachingGroup.id)
        .outerjoin(
            GroupMembership,
            and_(
                GroupMembership.group_id == ProgramAssignment.group_id,
                GroupMembership.user_id == actor.id,
                GroupMembership.left_at.is_(None),
                GroupMembership.joined_at <= now,
            ),
        )
        .where(
            or_(
                and_(
                    PlannedWorkout.occurrence_id.is_(None),
                    PlannedWorkout.created_by_user_id == actor.id,
                ),
                and_(
                    ProgramOccurrence.state == "scheduled",
                    or_(
                        ProgramAssignment.personal_user_id == actor.id,
                        group_workout_visible(ProgramAssignment.group_id, actor.id, now),
                    ),
                ),
            )
        )
    )


def _can_manage(row: CalendarRow, entitled: bool) -> bool:
    _, occurrence, assignment, group, member = row
    if occurrence is None:
        return True
    assert assignment is not None
    return (
        assignment.status == "active"
        and occurrence.schedule_epoch == assignment.schedule_epoch
        and any(item["item_key"] == str(occurrence.item_key) for item in assignment.snapshot_items)
        and (group is None or group_can_manage(group, member, entitled))
    )


def _provenance(row: CalendarRow) -> WorkoutProgramProvenance | None:
    _, occurrence, assignment, group, _ = row
    if occurrence is None:
        return None
    assert assignment is not None
    return WorkoutProgramProvenance(
        assignment_id=assignment.id,
        group_code=group.public_code if group is not None else None,
        schedule_epoch=occurrence.schedule_epoch,
        item_key=occurrence.item_key,
        cycle_index=occurrence.cycle_index,
        nominal_date=occurrence.nominal_date,
        nominal_starts_at=occurrence.nominal_starts_at,
        nominal_ends_at=occurrence.nominal_ends_at,
        overrides=OccurrenceOverrides(
            time=occurrence.time_overridden,
            title=occurrence.title_overridden,
            description=occurrence.description_overridden,
        ),
    )


def _response(row: CalendarRow) -> PlannedWorkoutResponse:
    return PlannedWorkoutResponse(
        **PlannedWorkoutResponse.model_validate(row[0]).model_dump(exclude={"program"}),
        program=_provenance(row),
    )


def _event(row: CalendarRow, entitled: bool) -> PlannedWorkoutEvent:
    can_manage = _can_manage(row, entitled)
    return PlannedWorkoutEvent(
        **_response(row).model_dump(),
        kind="planned_workout",
        can_edit=can_manage,
        can_delete=can_manage,
    )


def list_planned_workouts(
    db: Session, *, actor: User, range_start: datetime, range_end: datetime
) -> list[PlannedWorkoutEvent]:
    now = recurrence.now_utc()
    entitled = groups.is_entitled_coach(db, actor, now=now)
    statement = (
        _visible_workouts(actor, now)
        .where(PlannedWorkout.starts_at < range_end, PlannedWorkout.ends_at > range_start)
        .order_by(PlannedWorkout.starts_at, PlannedWorkout.id)
    )
    return [_event(row, entitled) for row in db.execute(statement)]


def read_planned_workout(db: Session, *, actor: User, workout_id: int) -> PlannedWorkoutEvent:
    now = recurrence.now_utc()
    statement = _visible_workouts(actor, now).where(PlannedWorkout.id == workout_id)
    row = db.execute(statement).one_or_none()
    if row is None:
        raise PlannedWorkoutNotFoundError
    return _event(row, groups.is_entitled_coach(db, actor, now=now))


def _locked_workout(db: Session, actor: User, workout_id: int) -> tuple[CalendarRow, datetime]:
    # The provenance link is immutable. Resolve it without a workout lock so mutations always
    # acquire group, assignment and workout locks in that order.
    hint = db.execute(
        select(PlannedWorkout.id, ProgramOccurrence.assignment_id, ProgramAssignment.group_id)
        .outerjoin(ProgramOccurrence, PlannedWorkout.occurrence_id == ProgramOccurrence.id)
        .outerjoin(ProgramAssignment, ProgramOccurrence.assignment_id == ProgramAssignment.id)
        .where(PlannedWorkout.id == workout_id)
    ).one_or_none()
    if hint is None:
        raise PlannedWorkoutNotFoundError
    if (
        hint.assignment_id is not None
        and lock_assignment(db, hint.assignment_id, hint.group_id) is None
    ):
        raise PlannedWorkoutNotFoundError
    now = recurrence.now_utc()
    entitled = hint.group_id is not None and groups.is_entitled_coach(db, actor, now=now)

    statement = (
        _visible_workouts(actor, now)
        .where(PlannedWorkout.id == workout_id)
        .with_for_update(of=PlannedWorkout)
        .execution_options(populate_existing=True)
    )
    row = db.execute(statement).one_or_none()
    if row is None:
        raise PlannedWorkoutNotFoundError
    if not _can_manage(row, entitled):
        raise PlannedWorkoutForbiddenError
    return row, now


def _commit(db: Session) -> None:
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise


def create_planned_workout(
    db: Session, *, user_id: int, workout_data: CreatePlannedWorkoutRequest
) -> PlannedWorkout:
    _validate_interval(workout_data["starts_at"], workout_data["ends_at"])
    workout = PlannedWorkout(created_by_user_id=user_id, **workout_data)
    db.add(workout)
    _commit(db)
    return workout


def update_planned_workout(
    db: Session, *, actor: User, workout_id: int, updates: UpdatePlannedWorkoutRequest
) -> PlannedWorkoutResponse:
    row, now = _locked_workout(db, actor, workout_id)
    workout, occurrence, _, _, _ = row
    _validate_interval(
        updates.get("starts_at", workout.starts_at), updates.get("ends_at", workout.ends_at)
    )
    changed = {field for field, value in updates.items() if getattr(workout, field) != value}
    for field in changed:
        setattr(workout, field, updates[field])
    if changed:
        workout.updated_at = now
        if occurrence is not None:
            occurrence.time_overridden |= bool(changed & {"starts_at", "ends_at"})
            occurrence.title_overridden |= "title" in changed
            occurrence.description_overridden |= "description" in changed
            occurrence.updated_at = now
    _commit(db)
    return _response(row)


def delete_planned_workout(db: Session, *, actor: User, workout_id: int) -> None:
    row, now = _locked_workout(db, actor, workout_id)
    workout, occurrence, _, _, _ = row
    if occurrence is None:
        db.delete(workout)
    else:
        occurrence.state = "skipped"
        occurrence.updated_at = now
    _commit(db)
