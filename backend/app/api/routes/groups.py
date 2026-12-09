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
    CreateGroupRequest,
    DiscoveryCode,
    GroupCode,
    GroupDetail,
    GroupDiscoveryCard,
    GroupErrorResponse,
    GroupPage,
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
PageLimit = Annotated[int, Query(ge=1, le=100)]
PageOffset = Annotated[int, Query(ge=0, le=2_147_483_647)]


@my_router.get("/groups")
def my_groups(
    actor: Actor, db: Database, limit: PageLimit = 20, offset: PageOffset = 0
) -> GroupPage[GroupDetail]:
    """List current group memberships, including archived groups, in group creation order."""
    return groups.list_my_groups(db, actor, limit, offset)


@router.get("/search")
def search_groups(
    request: Request,
    code: Annotated[DiscoveryCode, Query(description="One complete group or coach user code.")],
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


@router.post("", status_code=201)
def create_group(request: CreateGroupRequest, actor: Actor, db: Database) -> GroupDetail:
    """Create a group and its owner's membership in a single transaction."""
    return groups.create_group(db, actor, request)


@router.get("/{group_code}")
def group_detail(group_code: GroupCode, actor: Actor, db: Database) -> GroupDetail:
    """Read group details for a current member, including when archived."""
    return groups.load_group_access(db, group_code, actor).detail()
