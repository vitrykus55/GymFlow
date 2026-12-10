from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol
from uuid import UUID
from zoneinfo import ZoneInfo


class PatternItem(Protocol):
    @property
    def item_key(self) -> UUID: ...
    @property
    def day(self) -> int: ...
    @property
    def local_start(self) -> time: ...
    @property
    def duration_minutes(self) -> int: ...
    @property
    def title(self) -> str: ...
    @property
    def description(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class NominalSlot:
    item_key: UUID
    cycle_index: int
    nominal_date: date
    nominal_starts_at: datetime
    nominal_ends_at: datetime
    title: str
    description: str | None


def now_utc() -> datetime:
    return datetime.now(UTC)


def local_horizon(now: datetime, zone: ZoneInfo, cycle_days: int) -> tuple[date, date]:
    today = now.astimezone(zone).date()
    return today, today + timedelta(days=cycle_days)


def wall_clock_start(day: date, local_start: time, zone: ZoneInfo) -> datetime:
    wall = datetime.combine(day, local_start)
    instants = sorted({wall.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)})
    for instant in instants:
        if instant.astimezone(zone).replace(tzinfo=None) == wall:
            return instant
    # In a gap, advance by the size of the offset change (e.g. 02:30 becomes 03:30).
    return next(
        instant for instant in instants if instant.astimezone(zone).replace(tzinfo=None) > wall
    )


def nominal_slot(
    anchor: date, cycle_days: int, zone: ZoneInfo, item: PatternItem, cycle_index: int
) -> NominalSlot:
    day = anchor + timedelta(days=cycle_index * cycle_days + item.day - 1)
    start = wall_clock_start(day, item.local_start, zone)
    return NominalSlot(
        item.item_key,
        cycle_index,
        day,
        start,
        start + timedelta(minutes=item.duration_minutes),
        item.title,
        item.description,
    )


def slots_between(
    anchor: date,
    cycle_days: int,
    zone: ZoneInfo,
    items: Iterable[PatternItem],
    date_start: date,
    date_end: date,
) -> list[NominalSlot]:
    first = max(0, (date_start - anchor).days // cycle_days)
    last = (date_end - anchor).days // cycle_days
    pattern = tuple(items)
    slots = []
    for index in range(first, last + 1):
        for item in pattern:
            day_offset = index * cycle_days + item.day - 1
            if (date_start - anchor).days <= day_offset < (date_end - anchor).days:
                slots.append(nominal_slot(anchor, cycle_days, zone, item, index))
    return sorted(slots, key=lambda slot: (slot.nominal_starts_at, slot.cycle_index))
