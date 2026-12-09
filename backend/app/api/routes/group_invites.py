from typing import Annotated

from fastapi import APIRouter, Path, Response

from app.api.routes.groups import (
    ARCHIVED_GROUP,
    PRIVATE_GROUP,
    Actor,
    Database,
    PageLimit,
    PageOffset,
    group_errors,
    group_router_options,
)
from app.schemas.group_invites import CreateGroupInviteRequest, GroupInviteResponse
from app.schemas.groups import GroupCode, GroupDetail, GroupPage
from app.services import group_invites

router = APIRouter(**group_router_options)
InviteId = Annotated[
    int, Path(ge=1, le=9_223_372_036_854_775_807, description="Invitation ID from a list response.")
]


@router.post(
    "/groups/{group_code}/invites",
    status_code=201,
    responses=group_errors(
        forbidden="An entitled owner or manager is required.",
        missing="The group is inaccessible or the recipient is missing or inactive.",
        conflict="The group is archived, an invitation is pending, or the recipient is a member.",
    ),
)
def create_invite(
    group_code: GroupCode, request: CreateGroupInviteRequest, actor: Actor, db: Database
) -> GroupInviteResponse:
    """Invite an active user by their public code as an entitled owner or manager."""
    return group_invites.create_invite(db, actor, group_code, request.user_code)


@router.get(
    "/groups/{group_code}/invites",
    responses=group_errors(
        forbidden="An entitled owner or manager is required.",
        missing=PRIVATE_GROUP,
        conflict=ARCHIVED_GROUP,
    ),
)
def list_group_invites(
    group_code: GroupCode, actor: Actor, db: Database, limit: PageLimit = 20, offset: PageOffset = 0
) -> GroupPage[GroupInviteResponse]:
    """List the group's invitations, newest first, as an entitled owner or manager."""
    return group_invites.list_group_invites(db, actor, group_code, limit, offset)


@router.get("/users/me/group-invites")
def list_received_invites(
    actor: Actor, db: Database, limit: PageLimit = 20, offset: PageOffset = 0
) -> GroupPage[GroupInviteResponse]:
    """List invitations addressed to the signed-in user, newest first."""
    return group_invites.list_received_invites(db, actor, limit, offset)


@router.post(
    "/group-invites/{invite_id}/accept",
    responses=group_errors(
        missing="The invitation is missing or addressed to another user.",
        conflict="The invitation is resolved, the group is closed or full, or membership exists.",
    ),
)
def accept_invite(invite_id: InviteId, actor: Actor, db: Database) -> GroupDetail:
    """Accept an invitation as its recipient and join without a password."""
    return group_invites.accept_invite(db, actor, invite_id)


@router.post(
    "/group-invites/{invite_id}/decline",
    responses=group_errors(
        missing="The invitation is missing or addressed to another user.",
        conflict="The invitation is no longer pending.",
    ),
)
def decline_invite(invite_id: InviteId, actor: Actor, db: Database) -> GroupInviteResponse:
    """Decline a pending invitation as its recipient."""
    return group_invites.decline_invite(db, actor, invite_id)


@router.delete(
    "/group-invites/{invite_id}",
    status_code=204,
    response_class=Response,
    responses=group_errors(
        forbidden="An entitled owner or manager of the invitation's group is required.",
        missing="The invitation is missing or its group is inaccessible.",
        conflict="The group is archived or the invitation is no longer pending.",
    ),
)
def revoke_invite(invite_id: InviteId, actor: Actor, db: Database) -> Response:
    """Revoke a pending invitation as an entitled manager of its group."""
    group_invites.revoke_invite(db, actor, invite_id)
    return Response(status_code=204)
