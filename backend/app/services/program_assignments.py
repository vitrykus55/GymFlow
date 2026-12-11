from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.public_codes import is_unique_violation
from app.models.coaching_group import CoachingGroup, GroupMembership
from app.models.program_assignment import ProgramAssignment
from app.models.user import User
from app.schemas.program_assignments import (
    AssignmentCreate,
    AssignmentPage,
    AssignmentPermissions,
    AssignmentResponse,
    AssignmentStatus,
    GroupAssignmentTarget,
    PersonalAssignmentTarget,
)
from app.schemas.programs import CycleItemResponse
from app.services import groups, recurrence
from app.services.program_scheduling import materialize_window
from app.services.programs import ProgramError, get_program


@dataclass(frozen=True, slots=True)
class AssignmentAccess:
    assignment: ProgramAssignment
    group: CoachingGroup | None
    manages_target: bool

    @property
    def can_manage(self) -> bool:
        return self.manages_target and self.assignment.status != "ended"

    def response(self) -> AssignmentResponse:
        assignment = self.assignment
        target: PersonalAssignmentTarget | GroupAssignmentTarget
        if self.group is None:
            assert assignment.personal_user_id is not None
            target = PersonalAssignmentTarget(kind="personal", user_id=assignment.personal_user_id)
        else:
            target = GroupAssignmentTarget(
                kind="group", group_code=self.group.public_code, group_name=self.group.name
            )
        return AssignmentResponse(
            id=assignment.id,
            assigned_by_user_id=assignment.assigned_by_user_id,
            source_version=assignment.source_version,
            name=assignment.name,
            description=assignment.description,
            cycle_days=assignment.cycle_days,
            items=[CycleItemResponse.model_validate(item) for item in assignment.snapshot_items],
            anchor_date=assignment.anchor_date,
            time_zone=assignment.time_zone,
            status=assignment.status,
            version=assignment.version,
            activated_at=assignment.activated_at,
            updated_at=assignment.updated_at,
            paused_at=assignment.paused_at,
            ended_at=assignment.ended_at,
            target=target,
            permissions=AssignmentPermissions(can_manage=self.can_manage),
        )


def group_can_manage(group: CoachingGroup, member: GroupMembership | None, entitled: bool) -> bool:
    return member is not None and groups.GroupAccess(group, member, entitled).permissions.can_edit


def _current_member(
    db: Session, group: CoachingGroup, actor: User, now: datetime
) -> GroupMembership | None:
    member = groups.active_membership(db, group.id, actor.id)
    return member if member is not None and member.joined_at <= now else None


def load_assignment_group(
    db: Session, group_id: int, *, lock: bool, skip_locked: bool = False
) -> CoachingGroup | None:
    statement = select(CoachingGroup).where(CoachingGroup.id == group_id)
    if lock:
        statement = statement.with_for_update(read=True, of=CoachingGroup, skip_locked=skip_locked)
    return db.scalar(statement.execution_options(populate_existing=True))


def lock_assignment(
    db: Session, assignment_id: int, group_id: int | None, *, skip_locked: bool = False
) -> tuple[ProgramAssignment, CoachingGroup | None] | None:
    group = None
    if group_id is not None:
        group = load_assignment_group(db, group_id, lock=True, skip_locked=skip_locked)
        if group is None:
            return None
    assignment = db.scalar(
        select(ProgramAssignment)
        .where(ProgramAssignment.id == assignment_id)
        .with_for_update(skip_locked=skip_locked)
        .execution_options(populate_existing=True)
    )
    return (assignment, group) if assignment is not None else None


def assignment_access(
    db: Session, actor: User, assignment_id: int, *, write: bool = False
) -> tuple[AssignmentAccess, datetime]:
    # The target is immutable. Discover it before taking locks, then lock group before assignment.
    hint = db.execute(
        select(ProgramAssignment.group_id, ProgramAssignment.personal_user_id).where(
            ProgramAssignment.id == assignment_id
        )
    ).one_or_none()
    if hint is None:
        raise ProgramError(404, "Program assignment not found.")
    group_id, personal_user_id = hint
    if group_id is None and personal_user_id != actor.id:
        raise ProgramError(404, "Program assignment not found.")
    if write:
        locked = lock_assignment(db, assignment_id, group_id)
        if locked is None:
            raise ProgramError(404, "Program assignment not found.")
        assignment, group = locked
    else:
        assignment = db.get(ProgramAssignment, assignment_id)
        group = load_assignment_group(db, group_id, lock=False) if group_id is not None else None
        if assignment is None:
            raise ProgramError(404, "Program assignment not found.")
    now = recurrence.now_utc()

    if group is None:
        return AssignmentAccess(assignment, None, True), now
    member = _current_member(db, group, actor, now)
    if member is None:
        raise ProgramError(404, "Program assignment not found.")
    entitled = groups.is_entitled_coach(db, actor, now=now)
    return AssignmentAccess(assignment, group, group_can_manage(group, member, entitled)), now


def activate_assignment(db: Session, actor: User, request: AssignmentCreate) -> AssignmentResponse:
    group = groups.load_group(db, request.group_code) if request.group_code is not None else None
    program = get_program(db, actor.id, request.program_code, write=True)
    now = recurrence.now_utc()
    if group is not None:
        member = _current_member(db, group, actor, now)
        if member is None:
            raise ProgramError(404, "Group not found.")
        groups.ensure_open(group)
        if not group_can_manage(group, member, groups.is_entitled_coach(db, actor, now=now)):
            raise ProgramError(403, "You cannot manage programs for this group.")
    if program.archived_at is not None:
        raise ProgramError(409, "Archived workout programs cannot be activated.")
    assignment = ProgramAssignment(
        assigned_by_user_id=actor.id,
        personal_user_id=actor.id if group is None else None,
        group_id=group.id if group is not None else None,
        source_program_id=program.id,
        source_version=program.version,
        name=program.name,
        description=program.description,
        cycle_days=program.cycle_days,
        snapshot_items=[
            CycleItemResponse.model_validate(item).model_dump(mode="json") for item in program.items
        ],
        anchor_date=request.anchor_date,
        time_zone=request.time_zone,
        activated_at=now,
        generation_not_before=now,
        updated_at=now,
    )
    db.add(assignment)
    try:
        db.flush()
        materialize_window(db, assignment, now)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if any(
            is_unique_violation(exc, constraint)
            for constraint in (
                "uq_program_assignments_ongoing_personal",
                "uq_program_assignments_ongoing_group",
            )
        ):
            raise ProgramError(
                409, "This program already has an ongoing assignment for the target."
            ) from exc
        raise
    return AssignmentAccess(assignment, group, True).response()


def read_assignment(db: Session, actor: User, assignment_id: int) -> AssignmentResponse:
    access, _ = assignment_access(db, actor, assignment_id)
    return access.response()


def list_assignments(
    db: Session,
    actor: User,
    limit: int,
    offset: int,
    status: AssignmentStatus | None = None,
    group_code: str | None = None,
) -> AssignmentPage:
    now = recurrence.now_utc()
    entitled = groups.is_entitled_coach(db, actor, now=now)
    statement = (
        select(ProgramAssignment, CoachingGroup, GroupMembership)
        .outerjoin(CoachingGroup, CoachingGroup.id == ProgramAssignment.group_id)
        .outerjoin(
            GroupMembership,
            and_(
                GroupMembership.group_id == ProgramAssignment.group_id,
                GroupMembership.user_id == actor.id,
                GroupMembership.left_at.is_(None),
                GroupMembership.joined_at <= now,
            ),
        )
        .where(or_(ProgramAssignment.personal_user_id == actor.id, GroupMembership.id.is_not(None)))
        .order_by(ProgramAssignment.id)
        .offset(offset)
        .limit(limit + 1)
    )
    if group_code is not None:
        group = groups.load_group(db, group_code)
        if _current_member(db, group, actor, now) is None:
            raise ProgramError(404, "Group not found.")
        statement = statement.where(ProgramAssignment.group_id == group.id)
    if status is not None:
        statement = statement.where(ProgramAssignment.status == status)
    rows = db.execute(statement).all()
    return AssignmentPage(
        items=[
            AssignmentAccess(
                assignment, group, group is None or group_can_manage(group, member, entitled)
            ).response()
            for assignment, group, member in rows[:limit]
        ],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )
