from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from app.models.planned_workout import PlannedWorkout
from app.schemas.calendar import CreatePlannedWorkoutRequest, UpdatePlannedWorkoutRequest


class PlannedWorkoutNotFoundError(Exception):
    pass


class InvalidWorkoutIntervalError(ValueError):
    pass


def _validate_interval(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise InvalidWorkoutIntervalError("ends_at must be after starts_at.")


def _manageable_workout_filter(workout_id: int, user_id: int) -> tuple[ColumnElement[bool], ...]:
    return PlannedWorkout.id == workout_id, PlannedWorkout.created_by_user_id == user_id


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
    db: Session, *, user_id: int, workout_id: int, updates: UpdatePlannedWorkoutRequest
) -> PlannedWorkout:
    # Hold the row lock until commit so validation uses the latest stored boundaries.
    workout = db.scalar(
        select(PlannedWorkout)
        .where(*_manageable_workout_filter(workout_id, user_id))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if workout is None:
        raise PlannedWorkoutNotFoundError

    _validate_interval(
        updates.get("starts_at", workout.starts_at), updates.get("ends_at", workout.ends_at)
    )
    for field, value in updates.items():
        setattr(workout, field, value)
    if db.is_modified(workout):
        workout.updated_at = datetime.now(UTC)
    _commit(db)
    return workout


def delete_planned_workout(db: Session, *, user_id: int, workout_id: int) -> None:
    try:
        deleted_id = db.scalar(
            delete(PlannedWorkout)
            .where(*_manageable_workout_filter(workout_id, user_id))
            .returning(PlannedWorkout.id)
        )
        if deleted_id is None:
            raise PlannedWorkoutNotFoundError
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
