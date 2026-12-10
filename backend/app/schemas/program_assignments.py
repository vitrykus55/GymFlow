from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.calendar import UTCDateTime
from app.schemas.groups import GroupCode
from app.schemas.programs import (
    AnchorDate,
    CycleItemResponse,
    ProgramCode,
    ProgramRequest,
    TimeZoneName,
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
    id: int
    assigned_by_user_id: int = Field(description="Original creator of the assignment.")
    source_version: int = Field(description="Template version copied at activation.")
    name: str
    description: str | None
    cycle_days: int
    items: list[CycleItemResponse]
    anchor_date: date
    time_zone: str
    status: AssignmentStatus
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
