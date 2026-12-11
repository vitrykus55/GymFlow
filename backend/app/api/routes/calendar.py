from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query, Response, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.calendar import (
    CalendarErrorResponse,
    CalendarTimestamp,
    CreatePlannedWorkoutRequest,
    PlannedWorkoutEvent,
    PlannedWorkoutResponse,
    UpdatePlannedWorkoutRequest,
)
from app.services.calendar import (
    InvalidWorkoutIntervalError,
    PlannedWorkoutForbiddenError,
    PlannedWorkoutNotFoundError,
    create_planned_workout,
    delete_planned_workout,
    list_planned_workouts,
    read_planned_workout,
    update_planned_workout,
)

router = APIRouter(
    prefix="/calendar",
    tags=["calendar"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": CalendarErrorResponse,
            "description": "Send an active user's access token in the Authorization Bearer header.",
        }
    },
)

WORKOUT_NOT_FOUND = {
    "model": CalendarErrorResponse,
    "description": "The workout does not exist or is unavailable to this user.",
}
WORKOUT_WRITE_ERRORS = {
    status.HTTP_403_FORBIDDEN: {
        "model": CalendarErrorResponse,
        "description": "The caller can see the workout but does not have permission to change it.",
    },
    status.HTTP_404_NOT_FOUND: WORKOUT_NOT_FOUND,
}
WorkoutId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807, description="Workout ID.")]
_WORKOUT_EDIT_EXAMPLES = {
    "content": {
        "summary": "Change only the occurrence title",
        "value": {"title": "Leg day with paused squats"},
    },
    "drag": {
        "summary": "Move one occurrence in the calendar",
        "value": {
            "starts_at": "2026-12-18T19:00:00+01:00",
            "ends_at": "2026-12-18T20:15:00+01:00",
        },
    },
}


def _interval_validation_error(exc: InvalidWorkoutIntervalError) -> RequestValidationError:
    return RequestValidationError(
        [{"type": "value_error", "loc": ("body", "ends_at"), "msg": str(exc)}]
    )


@router.post(
    "/workouts",
    status_code=status.HTTP_201_CREATED,
    response_model=PlannedWorkoutResponse,
)
def create_workout(
    workout_data: CreatePlannedWorkoutRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PlannedWorkoutResponse:
    """Schedule a workout as the signed-in user and return it with UTC timestamps.

    The user may schedule past or overlapping workouts. Invalid fields or intervals return 422.
    """
    try:
        workout = create_planned_workout(db, user_id=current_user.id, workout_data=workout_data)
    except InvalidWorkoutIntervalError as exc:
        raise _interval_validation_error(exc) from exc
    return PlannedWorkoutResponse.model_validate(workout)


@router.get(
    "/workouts/{id}",
    response_model=PlannedWorkoutEvent,
    responses={status.HTTP_404_NOT_FOUND: WORKOUT_NOT_FOUND},
)
def read_workout(
    id: WorkoutId,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PlannedWorkoutEvent:
    """Read one visible workout by its numeric calendar ID.

    The response includes effective UTC times, current capabilities, and provenance for
    a generated workout. The creator records original attribution. Access depends on the
    personal target or effective group membership.
    """
    try:
        return read_planned_workout(db, actor=current_user, workout_id=id)
    except PlannedWorkoutNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Workout not found.") from exc


@router.patch(
    "/workouts/{id}",
    response_model=PlannedWorkoutResponse,
    responses=WORKOUT_WRITE_ERRORS,
)
def update_workout(
    id: WorkoutId,
    updates: Annotated[UpdatePlannedWorkoutRequest, Body(openapi_examples=_WORKOUT_EDIT_EXAMPLES)],
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PlannedWorkoutResponse:
    """Edit or reschedule one workout in place and return it with UTC timestamps.

    Omitted fields keep their stored values. Send a null description to clear it. A time
    change on a generated workout preserves its ID and moves only that occurrence. Title
    and description overrides are tracked independently. Content-only edits keep their
    fields when the assignment shifts and follow the new cadence for time.

    Timestamps require an explicit offset or Z. An invalid field or resulting interval
    returns 422. Visible read-only workouts return 403. Use the assignment shift command
    to move the cadence for future repetitions.
    """
    try:
        return update_planned_workout(db, actor=current_user, workout_id=id, updates=updates)
    except PlannedWorkoutNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Workout not found.") from exc
    except PlannedWorkoutForbiddenError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Workout is read-only.") from exc
    except InvalidWorkoutIntervalError as exc:
        raise _interval_validation_error(exc) from exc


@router.delete(
    "/workouts/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses=WORKOUT_WRITE_ERRORS,
)
def delete_workout(
    id: WorkoutId,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Skip a single generated occurrence or delete a manual workout.

    A generated workout becomes invisible by its numeric ID and in range queries.
    The skip persists through generation, pause/resume, and cadence shifts. A successful
    request returns 204 with an empty body. Visible read-only workouts return 403.
    """
    try:
        delete_planned_workout(db, actor=current_user, workout_id=id)
    except PlannedWorkoutNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Workout not found.") from exc
    except PlannedWorkoutForbiddenError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Workout is read-only.") from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/events", response_model=list[PlannedWorkoutEvent])
def list_events(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    range_start: Annotated[
        CalendarTimestamp,
        Query(alias="from", description="Inclusive range start with an explicit UTC offset or Z."),
    ],
    range_end: Annotated[
        CalendarTimestamp,
        Query(alias="to", description="Exclusive range end with an explicit UTC offset or Z."),
    ],
) -> list[PlannedWorkoutEvent]:
    """List visible workouts that overlap the half-open range [from, to).

    A workout matches when its start is before `to` and its end is after `from`.
    `to` must be after `from`. Events sort by start time, then ID. An empty range
    result is `[]`. Each event has effective UTC timestamps and server-computed
    `can_edit` and `can_delete` flags. Generated workouts also include assignment,
    group, and exception details under `program`. This read does not generate workouts.
    """
    if range_start >= range_end:
        raise RequestValidationError(
            [{"type": "value_error", "loc": ("query", "to"), "msg": "to must be after from."}]
        )

    return list_planned_workouts(
        db, actor=current_user, range_start=range_start, range_end=range_end
    )
