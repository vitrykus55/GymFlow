from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.groups import (
    EXAMPLE_GROUP_CODE,
    ChangeManagerRequest,
    CreateGroupRequest,
    DiscoveryCode,
    GroupCode,
    GroupDetail,
    GroupDiscoveryCard,
    GroupErrorResponse,
    GroupMember,
    GroupPage,
    JoinGroupRequest,
    TransferOwnershipRequest,
    UpdateGroupRequest,
    UserCode,
)
from app.services import groups


class GroupRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def group_handler(request: Request) -> Response:
            try:
                return await handler(request)
            except groups.GroupError as exc:
                raise HTTPException(exc.status_code, detail=exc.detail) from exc
            except RequestValidationError as exc:
                # Validation inputs and context can contain a password.
                errors = [
                    {key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()
                ]
                raise RequestValidationError(errors) from None

        return group_handler


group_router_options = {
    "tags": ["groups"],
    "route_class": GroupRoute,
    "responses": {401: {"model": GroupErrorResponse, "description": "A Bearer token is required."}},
}
router = APIRouter(prefix="/groups", **group_router_options)
my_router = APIRouter(prefix="/users/me", **group_router_options)
Actor = Annotated[User, Depends(get_current_user)]
Database = Annotated[Session, Depends(get_db)]
PageLimit = Annotated[int, Query(ge=1, le=100, description="Maximum items per page.")]
PageOffset = Annotated[int, Query(ge=0, le=2_147_483_647, description="Number of items to skip.")]


def group_errors(**statuses: str) -> dict[int, dict[str, Any]]:
    codes = {"forbidden": 403, "missing": 404, "conflict": 409}
    return {
        codes[name]: {"model": GroupErrorResponse, "description": description}
        for name, description in statuses.items()
    }


PRIVATE_GROUP = "Group missing or caller has no current membership."
ARCHIVED_GROUP = "The group is archived."


@my_router.get("/groups")
def my_groups(
    actor: Actor, db: Database, limit: PageLimit = 20, offset: PageOffset = 0
) -> GroupPage[GroupDetail]:
    """List current group memberships, including archived groups, in group creation order."""
    return groups.list_my_groups(db, actor, limit, offset)


@router.get("/search")
def search_groups(
    request: Request,
    code: Annotated[
        DiscoveryCode,
        Query(
            description="One complete group or coach user code, trimmed and lowercased.",
            examples=[EXAMPLE_GROUP_CODE],
        ),
    ],
    actor: Actor,
    db: Database,
    limit: PageLimit = 20,
    offset: PageOffset = 0,
) -> GroupPage[GroupDiscoveryCard]:
    """Find unarchived groups by exact group code or an active coach's user code."""
    if len(request.query_params.getlist("code")) != 1:
        raise RequestValidationError(
            [{"type": "value_error", "loc": ("query", "code"), "msg": "Provide one public code."}]
        )
    return groups.discover_groups(db, actor, code, limit, offset)


@router.post(
    "",
    status_code=201,
    responses=group_errors(forbidden="A coach role and current Coach Membership are required."),
)
def create_group(request: CreateGroupRequest, actor: Actor, db: Database) -> GroupDetail:
    """Create a group and its owner's membership in a single transaction."""
    return groups.create_group(db, actor, request)


@router.get("/{group_code}", responses=group_errors(missing=PRIVATE_GROUP))
def group_detail(group_code: GroupCode, actor: Actor, db: Database) -> GroupDetail:
    """Read group details for a current member, including when archived."""
    return groups.load_group_access(db, group_code, actor).detail()


@router.patch(
    "/{group_code}",
    responses=group_errors(
        forbidden="An entitled owner or manager is required.",
        missing=PRIVATE_GROUP,
        conflict=ARCHIVED_GROUP,
    ),
)
def update_group(
    group_code: GroupCode, request: UpdateGroupRequest, actor: Actor, db: Database
) -> GroupDetail:
    """Update metadata or rotate the password of an unarchived group."""
    return groups.update_group(db, actor, group_code, request)


@router.post(
    "/{group_code}/archive",
    responses=group_errors(
        forbidden="Only the owner can archive the group.",
        missing=PRIVATE_GROUP,
        conflict=ARCHIVED_GROUP,
    ),
)
def archive_group(group_code: GroupCode, actor: Actor, db: Database) -> GroupDetail:
    """Archive a group as its owner, retaining current membership and history."""
    return groups.archive_group(db, actor, group_code)


@router.post(
    "/{group_code}/join",
    responses=group_errors(
        forbidden="Incorrect group password.",
        missing="The group code is unknown.",
        conflict="The group is archived or full, or the caller already belongs to it.",
    ),
)
def join_group(
    group_code: GroupCode, request: JoinGroupRequest, actor: Actor, db: Database
) -> GroupDetail:
    """Join an unarchived group with its current password."""
    return groups.join_group(db, actor, group_code, request)


@router.post(
    "/{group_code}/leave",
    status_code=204,
    response_class=Response,
    responses=group_errors(missing=PRIVATE_GROUP, conflict="The owner cannot leave the group."),
)
def leave_group(group_code: GroupCode, actor: Actor, db: Database) -> Response:
    """Close the caller's current membership interval as a non-owner."""
    groups.leave_group(db, actor, group_code)
    return Response(status_code=204)


@router.get("/{group_code}/members", responses=group_errors(missing=PRIVATE_GROUP))
def list_members(
    group_code: GroupCode, actor: Actor, db: Database, limit: PageLimit = 20, offset: PageOffset = 0
) -> GroupPage[GroupMember]:
    """List current members and the caller's effective actions on each member."""
    return groups.list_members(db, actor, group_code, limit, offset)


@router.patch(
    "/{group_code}/members/{user_code}",
    responses=group_errors(
        forbidden="An entitled owner of the group format is required.",
        missing="The group or current target membership is inaccessible.",
        conflict="The group is archived or the target is ineligible for this change.",
    ),
)
def change_manager(
    group_code: GroupCode,
    user_code: UserCode,
    request: ChangeManagerRequest,
    actor: Actor,
    db: Database,
) -> GroupMember:
    """Grant or revoke the target member's manager assignment as the group owner."""
    return groups.change_manager(db, actor, group_code, user_code, request.is_manager)


@router.delete(
    "/{group_code}/members/{user_code}",
    status_code=204,
    response_class=Response,
    responses=group_errors(
        forbidden="An entitled owner or manager can remove an ordinary member.",
        missing="The group or current target membership is inaccessible.",
        conflict=ARCHIVED_GROUP,
    ),
)
def remove_member(
    group_code: GroupCode, user_code: UserCode, actor: Actor, db: Database
) -> Response:
    """Remove an ordinary member as an entitled owner or delegated manager."""
    groups.remove_member(db, actor, group_code, user_code)
    return Response(status_code=204)


@router.post(
    "/{group_code}/transfer-ownership",
    responses=group_errors(
        forbidden="An entitled owner of the group format is required.",
        missing="The group or current target membership is inaccessible.",
        conflict="The group is archived or the target is ineligible to own it.",
    ),
)
def transfer_ownership(
    group_code: GroupCode, request: TransferOwnershipRequest, actor: Actor, db: Database
) -> GroupDetail:
    """Transfer ownership to an entitled member and delegate the former owner."""
    return groups.transfer_ownership(db, actor, group_code, request.user_code)
