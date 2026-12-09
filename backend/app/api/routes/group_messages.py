from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.exceptions import RequestValidationError

from app.api.routes.groups import Actor, Database, PageLimit, group_router_options
from app.schemas.group_messages import (
    CreateGroupMessageRequest,
    GroupMessagePage,
    GroupMessageResponse,
)
from app.schemas.groups import GroupCode
from app.services import group_messages

router = APIRouter(prefix="/groups", **group_router_options)
MessageCursor = Annotated[
    int | None,
    Query(ge=1, le=9_223_372_036_854_775_807, description="Exclusive message ID cursor."),
]


@router.get("/{group_code}/messages")
def list_messages(
    group_code: GroupCode,
    actor: Actor,
    db: Database,
    limit: PageLimit = 20,
    before_id: MessageCursor = None,
    after_id: MessageCursor = None,
) -> GroupMessagePage:
    """Load recent or older history, or poll for newer messages, in ascending message ID order."""
    if before_id is not None and after_id is not None:
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("query", "after_id"),
                    "msg": "Provide either before_id or after_id.",
                }
            ]
        )
    return group_messages.list_messages(
        db, actor, group_code, limit=limit, before_id=before_id, after_id=after_id
    )


@router.post("/{group_code}/messages", status_code=201)
def post_message(
    group_code: GroupCode, request: CreateGroupMessageRequest, actor: Actor, db: Database
) -> GroupMessageResponse:
    """Persist a plain-text message as a current member of an unarchived group."""
    return group_messages.post_message(db, actor, group_code, request.body)
