from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Response, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.calendar import (
    CalendarErrorResponse,
    CreatePlannedWorkoutRequest,
    PlannedWorkoutResponse,
    UpdatePlannedWorkoutRequest,
)
from app.services.calendar import (
    InvalidWorkoutIntervalError,
    PlannedWorkoutNotFoundError,
    create_planned_workout,
    delete_planned_workout,
    update_planned_workout,
)

router = APIRouter(
    prefix="/calendar",
    tags=["calendar"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": CalendarErrorResponse,
            "description": "A valid Bearer access token is required.",
        }
    },
)

WORKOUT_NOT_FOUND = {
    "model": CalendarErrorResponse,
    "description": "The workout does not exist or is unavailable to this user.",
}
WorkoutId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807, description="Workout ID.")]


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


@router.patch(
    "/workouts/{id}",
    response_model=PlannedWorkoutResponse,
    responses={status.HTTP_404_NOT_FOUND: WORKOUT_NOT_FOUND},
)
def update_workout(
    id: WorkoutId,
    updates: UpdatePlannedWorkoutRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PlannedWorkoutResponse:
    """Edit or reschedule the signed-in user's workout and return it with UTC timestamps.

    Omitted fields keep their stored values. Send a null description to clear it.
    An invalid field or resulting interval returns 422.
    """
    try:
        workout = update_planned_workout(
            db, user_id=current_user.id, workout_id=id, updates=updates
        )
    except PlannedWorkoutNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Workout not found.") from exc
    except InvalidWorkoutIntervalError as exc:
        raise _interval_validation_error(exc) from exc
    return PlannedWorkoutResponse.model_validate(workout)


@router.delete(
    "/workouts/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={status.HTTP_404_NOT_FOUND: WORKOUT_NOT_FOUND},
)
def delete_workout(
    id: WorkoutId,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Delete a workout created by the signed-in user and return an empty response."""
    try:
        delete_planned_workout(db, user_id=current_user.id, workout_id=id)
    except PlannedWorkoutNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Workout not found.") from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
