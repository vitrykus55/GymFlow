import re
from datetime import UTC, datetime
from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    with_config,
)


def _require_explicit_offset(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[Tt ].+(?:[Zz]|[+-]\d{2}:?\d{2})", value
    ):
        raise ValueError("Use a timestamp with an explicit UTC offset or Z.")
    return value


def _as_utc(value: datetime) -> datetime:
    try:
        return value.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("The timestamp is outside the supported UTC range.") from exc


def _validate_text(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Text cannot contain a null character.")
    return value


UTCDateTime = Annotated[AwareDatetime, AfterValidator(_as_utc)]
CalendarTimestamp = Annotated[UTCDateTime, BeforeValidator(_require_explicit_offset)]
WorkoutTitle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
    AfterValidator(_validate_text),
    Field(description="Workout title, trimmed before storing. Must contain non-whitespace text."),
]
WorkoutDescription = Annotated[
    str,
    StringConstraints(max_length=5_000),
    AfterValidator(_validate_text),
    Field(description="Optional plain-text workout notes."),
]
WorkoutStart = Annotated[
    CalendarTimestamp, Field(description="Workout start with an explicit UTC offset or Z.")
]
WorkoutEnd = Annotated[
    CalendarTimestamp,
    Field(description="Workout end with an explicit UTC offset or Z. Must be after the start."),
]


@with_config(ConfigDict(extra="forbid"))
class CreatePlannedWorkoutRequest(TypedDict):
    title: WorkoutTitle
    description: NotRequired[WorkoutDescription | None]
    starts_at: WorkoutStart
    ends_at: WorkoutEnd


@with_config(ConfigDict(extra="forbid"))
class UpdatePlannedWorkoutRequest(TypedDict, total=False):
    title: WorkoutTitle
    description: WorkoutDescription | None
    starts_at: WorkoutStart
    ends_at: WorkoutEnd


class PlannedWorkoutResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_by_user_id: int = Field(description="ID of the user who created the workout.")
    title: str
    description: str | None
    starts_at: UTCDateTime = Field(description="Workout start in UTC.")
    ends_at: UTCDateTime = Field(description="Workout end in UTC.")
    created_at: UTCDateTime = Field(description="Creation timestamp in UTC.")
    updated_at: UTCDateTime = Field(description="Last update timestamp in UTC.")


class PlannedWorkoutEvent(PlannedWorkoutResponse):
    kind: Literal["planned_workout"] = Field(description="The calendar event type.")
    can_edit: bool = Field(description="Whether the signed-in user may edit this workout.")
    can_delete: bool = Field(description="Whether the signed-in user may delete this workout.")


class CalendarErrorResponse(BaseModel):
    detail: str
