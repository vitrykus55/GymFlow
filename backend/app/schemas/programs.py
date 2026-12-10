from datetime import date, time
from typing import Annotated, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.public_codes import PROGRAM_CODE_PATTERN, normalize_public_code
from app.schemas.calendar import UTCDateTime, WorkoutDescription, WorkoutTitle

ProgramCode = Annotated[
    str,
    StringConstraints(pattern=PROGRAM_CODE_PATTERN),
    BeforeValidator(normalize_public_code),
]
CycleDays = Annotated[int, Field(ge=1, le=366, strict=True)]
Version = Annotated[int, Field(ge=1, le=2_147_483_647, strict=True)]
AnchorDate = Annotated[date, Field(ge=date(1900, 1, 1), le=date(9990, 12, 31))]


def _validate_time_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Use an IANA time zone such as Europe/Warsaw.") from exc
    return value


TimeZoneName = Annotated[
    str, StringConstraints(min_length=1, max_length=128), AfterValidator(_validate_time_zone)
]


class ProgramRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CycleItemInput(ProgramRequest):
    item_key: UUID | None = Field(
        default=None, description="Omit for a new item. Keep the existing key when editing an item."
    )
    day: Annotated[int, Field(ge=1, le=366, strict=True, description="One-based cycle day.")]
    local_start: time = Field(description="Local wall-clock time without a UTC offset.")
    duration_minutes: Annotated[int, Field(ge=1, le=1440, strict=True)]
    title: WorkoutTitle
    description: WorkoutDescription | None = None

    @field_validator("local_start", mode="before")
    @classmethod
    def require_wall_time(cls, value: object) -> object:
        if not isinstance(value, (str, time)):
            raise ValueError("Use a local time string such as 18:30.")
        return value

    @field_validator("local_start")
    @classmethod
    def reject_time_zone(cls, value: time) -> time:
        if value.tzinfo is not None:
            raise ValueError("Local time must have no UTC offset.")
        return value


class CycleItemResponse(CycleItemInput):
    model_config = ConfigDict(from_attributes=True)

    item_key: UUID


class ProgramPattern(ProgramRequest):
    cycle_days: CycleDays
    items: Annotated[list[CycleItemInput], Field(min_length=1, max_length=128)]

    @model_validator(mode="after")
    def validate_items(self) -> Self:
        if any(item.day > self.cycle_days for item in self.items):
            raise ValueError("Each item day must fit within the cycle.")
        item_keys = [item.item_key for item in self.items if item.item_key is not None]
        if len(set(item_keys)) != len(item_keys):
            raise ValueError("Each item key may appear only once.")
        return self


class ProgramCreate(ProgramPattern):
    name: WorkoutTitle
    description: WorkoutDescription | None = None


class VersionCommand(ProgramRequest):
    expected_version: Version = Field(description="The version returned by the last read.")


class ProgramEdit(ProgramCreate, VersionCommand):
    pass


class ProgramResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_code: str
    name: str
    description: str | None
    cycle_days: int
    items: list[CycleItemResponse]
    version: int
    created_at: UTCDateTime
    updated_at: UTCDateTime
    archived_at: UTCDateTime | None


class ProgramPage(BaseModel):
    items: list[ProgramResponse]
    limit: int
    offset: int
    has_more: bool


class PreviewRequest(ProgramRequest):
    anchor_date: AnchorDate
    time_zone: TimeZoneName
    cycles: Annotated[int, Field(ge=1, le=4, strict=True)] = 1


class PreviewSlot(BaseModel):
    item_key: UUID
    cycle_index: int = Field(description="Zero-based repetition index counted from the anchor.")
    nominal_date: date
    nominal_starts_at: UTCDateTime
    nominal_ends_at: UTCDateTime
    title: str
    description: str | None


class ProgramPreview(BaseModel):
    horizon_start: date = Field(description="Today's date in the selected time zone.")
    horizon_end_exclusive: date = Field(description="First date outside the one-cycle horizon.")
    slots: list[PreviewSlot]


class ProgramErrorResponse(BaseModel):
    detail: str
