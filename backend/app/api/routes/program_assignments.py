from typing import Annotated

from fastapi import APIRouter, Body, Path, Query

from app.api.routes.programs import (
    PROGRAM_AUTH,
    Actor,
    Database,
    PageLimit,
    PageOffset,
    ProgramRoute,
    program_errors,
)
from app.schemas.groups import EXAMPLE_GROUP_CODE, GroupCode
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
from app.schemas.programs import EXAMPLE_PROGRAM_CODE, VersionCommand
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
_PERSONAL_ACTIVATION = {
    "program_code": EXAMPLE_PROGRAM_CODE,
    "anchor_date": "2026-12-14",
    "time_zone": "Europe/Warsaw",
}
_ACTIVATION_EXAMPLES = {
    "personal": {
        "summary": "Start the program in my calendar",
        "value": _PERSONAL_ACTIVATION,
    },
    "group": {
        "summary": "Start a shared program for one group",
        "value": {**_PERSONAL_ACTIVATION, "group_code": EXAMPLE_GROUP_CODE},
    },
}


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
    request: Annotated[AssignmentCreate, Body(openapi_examples=_ACTIVATION_EXAMPLES)],
    actor: Actor,
    db: Database,
) -> AssignmentResponse:
    """Activate a snapshot of the caller's template for one selected target.

    Omit `group_code` for personal activation. A group activation requires an open group
    and an owner or delegated manager with current Coach Membership. One shared workout
    is created per occurrence. Each target can have one active or paused assignment of
    the same template, with concurrent duplicates returning 409.

    The calendar is filled for the current one-cycle horizon, starting no earlier than
    activation and the anchor. A later anchor is valid. Use the returned assignment ID
    for schedule commands and preview, and calendar workout IDs for individual changes.
    """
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
    """Read the schedule, target, status, version, and effective permissions.

    Current group members can read the assignment snapshot. The source template remains
    private to its owner. Group management requires the current group role and entitlement.
    """
    return assignments.read_assignment(db, actor, assignment_id)


@router.get("/{assignment_id}/preview", responses=program_errors(missing=ASSIGNMENT_NOT_FOUND))
def preview_assignment(
    assignment_id: AssignmentId,
    query: Annotated[AssignmentPreviewQuery, Query()],
    actor: Actor,
    db: Database,
) -> AssignmentPreview:
    """Preview one to four cycles without changing the calendar.

    The horizon is half-open and exactly one assignment cycle long, starting on the current
    local date. The preview has its own exclusive end date and may cover a longer period.
    Compare nominal and effective times to identify a move. A visible persisted workout
    has a workout ID. Projected slots have no ID, and hidden, skipped, and retired slots
    represent exceptions or lifecycle decisions. A moved workout can also appear by its
    effective time when its nominal date lies outside the nominal range.
    """
    return program_lifecycle.preview_assignment(db, actor, assignment_id, query.cycles)


@router.put("/{assignment_id}", responses=ASSIGNMENT_WRITE_ERRORS)
def edit_assignment(
    assignment_id: AssignmentId, request: AssignmentEdit, actor: Actor, db: Database
) -> AssignmentResponse:
    """Replace the assignment snapshot using its current version.

    Send every item to keep, reusing its `item_key` to preserve identity across reordering.
    Omit the key for a new item. Removing an item retires its future occurrences and
    exceptions. Changing the cycle length begins a new cadence revision and reconciles
    future occurrences. Started workouts and completed history retain their times.
    An item key outside this snapshot returns 422.
    """
    return program_lifecycle.edit_assignment(db, actor, assignment_id, request)


@router.post("/{assignment_id}/pause", responses=ASSIGNMENT_WRITE_ERRORS)
def pause_assignment(
    assignment_id: AssignmentId, request: VersionCommand, actor: Actor, db: Database
) -> AssignmentResponse:
    """Pause an active assignment and hide upcoming workouts while retaining exceptions.

    A workout that has already started remains visible according to calendar permissions.
    """
    return program_lifecycle.change_status(db, actor, assignment_id, request, "pause")


@router.post("/{assignment_id}/resume", responses=ASSIGNMENT_WRITE_ERRORS)
def resume_assignment(
    assignment_id: AssignmentId, request: VersionCommand, actor: Actor, db: Database
) -> AssignmentResponse:
    """Resume a paused assignment at its existing phase and refill the current horizon.

    Starts that elapsed during the pause expire without backfill. Previously moved
    workouts with effective starts still ahead resume at their chosen times.
    """
    return program_lifecycle.change_status(db, actor, assignment_id, request, "resume")


@router.post("/{assignment_id}/end", responses=ASSIGNMENT_WRITE_ERRORS)
def end_assignment(
    assignment_id: AssignmentId, request: VersionCommand, actor: Actor, db: Database
) -> AssignmentResponse:
    """End an active or paused assignment, hide future events, and retain history.

    Ending is terminal. A subsequent activation creates a new assignment.
    """
    return program_lifecycle.change_status(db, actor, assignment_id, request, "end")


@router.post(
    "/{assignment_id}/shift",
    responses=ASSIGNMENT_WRITE_ERRORS
    | {
        409: {
            **ASSIGNMENT_WRITE_ERRORS[409],
            "content": {
                "application/json": {
                    "example": {"detail": "Version conflict. Current version is 5."}
                }
            },
        }
    },
)
def shift_assignment(
    assignment_id: AssignmentId, request: ShiftCommand, actor: Actor, db: Database
) -> AssignmentResponse:
    """Shift the selected assignment by 1 to 366 local calendar days in either direction.

    Positive values move the cadence later. Calendar history is preserved, moved
    occurrences retain their chosen times, content-only edits move with the cadence,
    and skips remain skipped. A negative shift does not generate retrospective workouts.
    Reusing the version from a successful request returns 409. Read the assignment again
    before submitting a new shift.
    """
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
