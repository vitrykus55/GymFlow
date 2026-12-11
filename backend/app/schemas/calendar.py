import re
from datetime import UTC, date, datetime
from typing import Annotated, Literal, NotRequired, TypedDict
from uuid import UUID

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


class OccurrenceOverrides(BaseModel):
    time: bool = False
    title: bool = False
    description: bool = False


class WorkoutProgramProvenance(BaseModel):
    assignment_id: int = Field(description="Numeric ID of the program assignment.")
    group_code: str | None = Field(description="Public group code for a shared group workout.")
    schedule_epoch: int = Field(description="Assignment cycle-length revision for this occurrence.")
    item_key: UUID
    cycle_index: int = Field(description="Zero-based repetition index counted from the anchor.")
    nominal_date: date = Field(description="Scheduled local date before a workout time override.")
    nominal_starts_at: UTCDateTime
    nominal_ends_at: UTCDateTime
    overrides: OccurrenceOverrides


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
    program: WorkoutProgramProvenance | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Occurrence provenance, present for program-generated workouts.",
    )


class PlannedWorkoutEvent(PlannedWorkoutResponse):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": 204,
                    "created_by_user_id": 17,
                    "title": "Leg day",
                    "description": "Squats and split squats",
                    "starts_at": "2026-12-18T18:00:00Z",
                    "ends_at": "2026-12-18T19:15:00Z",
                    "created_at": "2026-12-10T09:00:00Z",
                    "updated_at": "2026-12-11T09:00:00Z",
                    "kind": "planned_workout",
                    "can_edit": False,
                    "can_delete": False,
                    "program": {
                        "assignment_id": 31,
                        "group_code": "grp_4af18cdc782e4d97801e3446b7b31f5c",
                        "schedule_epoch": 1,
                        "item_key": "7849316e-f1e6-4cc7-9e6d-571d2f2c3b9a",
                        "cycle_index": 0,
                        "nominal_date": "2026-12-14",
                        "nominal_starts_at": "2026-12-14T17:00:00Z",
                        "nominal_ends_at": "2026-12-14T18:15:00Z",
                        "overrides": {"time": True, "title": False, "description": False},
                    },
                }
            ]
        }
    )

    kind: Literal["planned_workout"] = Field(description="The calendar event type.")
    can_edit: bool = Field(description="Whether the signed-in user may edit this workout.")
    can_delete: bool = Field(description="Whether the signed-in user may delete this workout.")


class CalendarErrorResponse(BaseModel):
    detail: str
