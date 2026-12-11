from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.public_codes import PUBLIC_CODE_ATTEMPTS, is_unique_violation, new_program_code
from app.models.workout_program import WorkoutProgram, WorkoutProgramItem
from app.schemas.programs import (
    CycleItemInput,
    PreviewRequest,
    PreviewSlot,
    ProgramCreate,
    ProgramEdit,
    ProgramPreview,
    VersionCommand,
)
from app.services import recurrence


class ProgramError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def check_version(current: int, expected: int) -> None:
    if current != expected:
        raise ProgramError(409, f"Version conflict. Current version is {current}.")


def list_programs(db: Session, owner_id: int, limit: int, offset: int) -> list[WorkoutProgram]:
    return list(
        db.scalars(
            select(WorkoutProgram)
            .where(WorkoutProgram.owner_id == owner_id)
            .order_by(WorkoutProgram.id)
            .limit(limit)
            .offset(offset)
        )
    )


def get_program(db: Session, owner_id: int, code: str, *, write: bool = False) -> WorkoutProgram:
    statement = select(WorkoutProgram).where(
        WorkoutProgram.owner_id == owner_id, WorkoutProgram.public_code == code
    )
    if write:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    program = db.scalar(statement)
    if program is None:
        raise ProgramError(404, "Workout program not found.")
    return program


def _replace_items(program: WorkoutProgram, items: list[CycleItemInput]) -> None:
    current = {item.item_key: item for item in program.items}
    replacements = []
    for position, data in enumerate(items):
        if data.item_key is None:
            item = WorkoutProgramItem()
        else:
            item = current.get(data.item_key)
            if item is None:
                raise ProgramError(422, "Item key must identify an item in this program.")
        item.position = position
        for field, value in data.model_dump(exclude={"item_key"}).items():
            setattr(item, field, value)
        replacements.append(item)
    program.items[:] = replacements


def create_program(db: Session, owner_id: int, request: ProgramCreate) -> WorkoutProgram:
    for _ in range(PUBLIC_CODE_ATTEMPTS):
        program = WorkoutProgram(
            owner_id=owner_id,
            public_code=new_program_code(),
            **request.model_dump(exclude={"items"}),
        )
        _replace_items(program, request.items)
        try:
            with db.begin_nested():
                db.add(program)
                db.flush()
        except IntegrityError as exc:
            if not is_unique_violation(exc, "uq_workout_programs_public_code"):
                raise
            continue
        db.commit()
        return program
    raise ProgramError(503, "Could not allocate a program code. Try again.")


def edit_program(db: Session, owner_id: int, code: str, request: ProgramEdit) -> WorkoutProgram:
    program = get_program(db, owner_id, code, write=True)
    check_version(program.version, request.expected_version)
    if program.archived_at is not None:
        raise ProgramError(409, "Archived workout programs cannot be edited.")
    _replace_items(program, request.items)
    program.name = request.name
    program.description = request.description
    program.cycle_days = request.cycle_days
    program.version += 1
    program.updated_at = recurrence.now_utc()
    db.commit()
    return program


def archive_program(
    db: Session, owner_id: int, code: str, request: VersionCommand
) -> WorkoutProgram:
    program = get_program(db, owner_id, code, write=True)
    check_version(program.version, request.expected_version)
    if program.archived_at is None:
        program.archived_at = program.updated_at = recurrence.now_utc()
        program.version += 1
    db.commit()
    return program


def preview_program(
    db: Session, owner_id: int, code: str, request: PreviewRequest
) -> ProgramPreview:
    program = get_program(db, owner_id, code)
    zone = ZoneInfo(request.time_zone)
    now = recurrence.now_utc()
    today, horizon_end = recurrence.local_horizon(now, zone, program.cycle_days)
    start = max(today, request.anchor_date)
    end = start + timedelta(days=request.cycles * program.cycle_days)
    slots = recurrence.slots_between(
        request.anchor_date, program.cycle_days, zone, program.items, start, end
    )
    return ProgramPreview(
        horizon_start=today,
        horizon_end_exclusive=horizon_end,
        slots=[
            PreviewSlot.model_validate(slot, from_attributes=True)
            for slot in slots
            if slot.nominal_starts_at >= now
        ],
    )
