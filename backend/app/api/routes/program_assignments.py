from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.routes.programs import (
    PROGRAM_AUTH,
    Actor,
    Database,
    PageLimit,
    PageOffset,
    ProgramRoute,
    program_errors,
)
from app.schemas.groups import GroupCode
from app.schemas.program_assignments import (
    AssignmentCreate,
    AssignmentEdit,
    AssignmentPage,
    AssignmentPreview,
    AssignmentPreviewQuery,
    AssignmentResponse,
    AssignmentStatus,
    ShiftCommand,
)
from app.schemas.programs import VersionCommand
from app.services import program_assignments as assignments
from app.services import program_lifecycle

router_options = {
    "tags": ["program assignments"],
    "route_class": ProgramRoute,
    "responses": PROGRAM_AUTH,
}
router = APIRouter(prefix="/program-assignments", **router_options)
group_router = APIRouter(prefix="/groups", **router_options)

AssignmentId = Annotated[
    int, Path(ge=1, le=9_223_372_036_854_775_807, description="Numeric assignment ID.")
]
StatusFilter = Annotated[
    AssignmentStatus | None, Query(description="Filter by assignment lifecycle status.")
]
ASSIGNMENT_NOT_FOUND = "The assignment does not exist or is unavailable to the caller."
PRIVATE_GROUP = "Group missing or caller has no current membership."
ASSIGNMENT_WRITE_ERRORS = program_errors(
    forbidden="Managing a group assignment requires an entitled owner or manager.",
    missing=ASSIGNMENT_NOT_FOUND,
    conflict="The version is stale, or the assignment status does not allow this command.",
)


@router.post(
    "",
    status_code=201,
    responses=program_errors(
        forbidden="Activating a group assignment requires an entitled owner or manager.",
        missing="The caller's template or the specified group is unavailable.",
        conflict="The template or group is archived, or this target has an ongoing assignment.",
    ),
)
def activate_assignment(
    request: AssignmentCreate, actor: Actor, db: Database
) -> AssignmentResponse:
    """Activate a snapshot of the caller's template for one personal calendar or group."""
    return assignments.activate_assignment(db, actor, request)


@router.get("")
def list_assignments(
    actor: Actor,
    db: Database,
    limit: PageLimit = 20,
    offset: PageOffset = 0,
    status: StatusFilter = None,
) -> AssignmentPage:
    """List visible personal assignments and assignments of current coaching groups."""
    return assignments.list_assignments(db, actor, limit, offset, status=status)


@router.get("/{assignment_id}", responses=program_errors(missing=ASSIGNMENT_NOT_FOUND))
def read_assignment(assignment_id: AssignmentId, actor: Actor, db: Database) -> AssignmentResponse:
    """Read an independent assignment snapshot and the caller's effective permissions."""
    return assignments.read_assignment(db, actor, assignment_id)


@router.get("/{assignment_id}/preview", responses=program_errors(missing=ASSIGNMENT_NOT_FOUND))
def preview_assignment(
    assignment_id: AssignmentId,
    query: Annotated[AssignmentPreviewQuery, Query()],
    actor: Actor,
    db: Database,
) -> AssignmentPreview:
    """Preview nominal slots, effective times and exceptions without changing the calendar."""
    return program_lifecycle.preview_assignment(db, actor, assignment_id, query.cycles)


@router.put("/{assignment_id}", responses=ASSIGNMENT_WRITE_ERRORS)
def edit_assignment(
    assignment_id: AssignmentId, request: AssignmentEdit, actor: Actor, db: Database
) -> AssignmentResponse:
    """Edit the assignment's independent pattern using its current version and item keys."""
    return program_lifecycle.edit_assignment(db, actor, assignment_id, request)


@router.post("/{assignment_id}/pause", responses=ASSIGNMENT_WRITE_ERRORS)
def pause_assignment(
    assignment_id: AssignmentId, request: VersionCommand, actor: Actor, db: Database
) -> AssignmentResponse:
    """Pause active generation and hide upcoming workouts while retaining exceptions."""
    return program_lifecycle.change_status(db, actor, assignment_id, request, "pause")


@router.post("/{assignment_id}/resume", responses=ASSIGNMENT_WRITE_ERRORS)
def resume_assignment(
    assignment_id: AssignmentId, request: VersionCommand, actor: Actor, db: Database
) -> AssignmentResponse:
    """Resume a paused assignment at its existing phase and refill the current horizon."""
    return program_lifecycle.change_status(db, actor, assignment_id, request, "resume")


@router.post("/{assignment_id}/end", responses=ASSIGNMENT_WRITE_ERRORS)
def end_assignment(
    assignment_id: AssignmentId, request: VersionCommand, actor: Actor, db: Database
) -> AssignmentResponse:
    """End generation permanently and remove future events from the calendar."""
    return program_lifecycle.change_status(db, actor, assignment_id, request, "end")


@router.post("/{assignment_id}/shift", responses=ASSIGNMENT_WRITE_ERRORS)
def shift_assignment(
    assignment_id: AssignmentId, request: ShiftCommand, actor: Actor, db: Database
) -> AssignmentResponse:
    """Shift the schedule by signed local calendar days using its current version."""
    return program_lifecycle.shift_assignment(db, actor, assignment_id, request)


@group_router.get(
    "/{group_code}/program-assignments", responses=program_errors(missing=PRIVATE_GROUP)
)
def list_group_assignments(
    group_code: GroupCode,
    actor: Actor,
    db: Database,
    limit: PageLimit = 20,
    offset: PageOffset = 0,
    status: StatusFilter = None,
) -> AssignmentPage:
    """List a specific coaching group's assignments as a current member of that group."""
    return assignments.list_assignments(
        db, actor, limit, offset, status=status, group_code=group_code
    )
