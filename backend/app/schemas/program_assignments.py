from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.calendar import OccurrenceOverrides, UTCDateTime
from app.schemas.groups import GroupCode
from app.schemas.programs import (
    AnchorDate,
    CycleItemResponse,
    PreviewSlot,
    ProgramCode,
    ProgramCreate,
    ProgramRequest,
    TimeZoneName,
    VersionCommand,
)

AssignmentStatus = Literal["active", "paused", "ended"]


class AssignmentCreate(ProgramRequest):
    program_code: ProgramCode = Field(description="Public code of a template owned by the caller.")
    group_code: GroupCode | None = Field(
        default=None, description="Target group's public code. Omit for a personal assignment."
    )
    anchor_date: AnchorDate = Field(description="Local date of cycle day one.")
    time_zone: TimeZoneName = Field(description="IANA time zone for this schedule.")


class PersonalAssignmentTarget(BaseModel):
    kind: Literal["personal"] = "personal"
    user_id: int


class GroupAssignmentTarget(BaseModel):
    kind: Literal["group"] = "group"
    group_code: str
    group_name: str


AssignmentTarget = Annotated[
    PersonalAssignmentTarget | GroupAssignmentTarget, Field(discriminator="kind")
]


class AssignmentPermissions(BaseModel):
    can_manage: bool = Field(description="Whether the caller may manage this assignment.")


class AssignmentResponse(BaseModel):
    id: int = Field(description="Numeric ID used to read, preview, or manage this assignment.")
    assigned_by_user_id: int = Field(description="Original creator of the assignment.")
    source_version: int = Field(description="Template version copied at activation.")
    name: str
    description: str | None
    cycle_days: int
    items: list[CycleItemResponse]
    anchor_date: date
    time_zone: str
    status: AssignmentStatus = Field(
        description="Active generates workouts, paused stops generation, and ended is terminal."
    )
    version: int
    activated_at: UTCDateTime
    updated_at: UTCDateTime
    paused_at: UTCDateTime | None
    ended_at: UTCDateTime | None
    target: AssignmentTarget
    permissions: AssignmentPermissions


class AssignmentPage(BaseModel):
    items: list[AssignmentResponse]
    limit: int
    offset: int
    has_more: bool


class AssignmentEdit(ProgramCreate, VersionCommand):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "expected_version": 2,
                    "name": "Strength and mobility",
                    "cycle_days": 6,
                    "items": [
                        {
                            "item_key": "7849316e-f1e6-4cc7-9e6d-571d2f2c3b9a",
                            "day": 1,
                            "local_start": "18:30",
                            "duration_minutes": 60,
                            "title": "Workout A",
                        },
                        {
                            "day": 3,
                            "local_start": "19:30",
                            "duration_minutes": 35,
                            "title": "Workout B",
                        },
                    ],
                }
            ]
        }
    )


class ShiftCommand(VersionCommand):
    model_config = ConfigDict(json_schema_extra={"examples": [{"days": 1, "expected_version": 4}]})

    days: int = Field(
        strict=True,
        ge=-366,
        le=366,
        description="Signed local calendar days. Positive values move the schedule later.",
        json_schema_extra={"not": {"const": 0}},
    )

    @field_validator("days")
    @classmethod
    def reject_zero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("The shift must be nonzero.")
        return value


class AssignmentPreviewQuery(ProgramRequest):
    cycles: int = Field(default=1, ge=1, le=4, description="Number of cycles to preview.")


class AssignmentPreviewSlot(PreviewSlot):
    schedule_epoch: int = Field(description="Cadence revision of this logical occurrence.")
    status: Literal["projected", "scheduled", "hidden", "skipped", "retired"] = Field(
        description="Occurrence state. A projected slot has no persisted calendar workout."
    )
    workout_id: int | None = Field(default=None, description="ID of the visible calendar workout.")
    effective_starts_at: UTCDateTime | None = Field(
        default=None, description="UTC start after applying a manual time override, if present."
    )
    effective_ends_at: UTCDateTime | None = Field(
        default=None, description="UTC end after applying a manual time override, if present."
    )
    overrides: OccurrenceOverrides = Field(default_factory=OccurrenceOverrides)


class AssignmentPreview(BaseModel):
    horizon_start: date = Field(description="Current date in the assignment's time zone.")
    horizon_end_exclusive: date = Field(description="First date outside the one-cycle horizon.")
    preview_start: date = Field(description="First local date of the nominal preview range.")
    preview_end_exclusive: date = Field(description="First local date after the nominal preview.")
    slots: list[AssignmentPreviewSlot]
