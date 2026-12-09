from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.exceptions import RequestValidationError

from app.api.routes.groups import (
    ARCHIVED_GROUP,
    PRIVATE_GROUP,
    Actor,
    Database,
    PageLimit,
    group_errors,
    group_router_options,
)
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
    Query(
        ge=1,
        le=9_223_372_036_854_775_807,
        description="Exclusive message ID cursor. Send only one of before_id and after_id.",
    ),
]


@router.get("/{group_code}/messages", responses=group_errors(missing=PRIVATE_GROUP))
def list_messages(
    group_code: GroupCode,
    actor: Actor,
    db: Database,
    limit: PageLimit = 20,
    before_id: MessageCursor = None,
    after_id: MessageCursor = None,
) -> GroupMessagePage:
    """Load the newest page by default, page backward before an ID, or poll after an ID.

    Every page is in ascending ID order. When a forward page has_more, poll again with
    after_id from its last returned message. For history, page from the oldest returned ID.
    Current members can read archived history.
    """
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


@router.post(
    "/{group_code}/messages",
    status_code=201,
    responses=group_errors(missing=PRIVATE_GROUP, conflict=ARCHIVED_GROUP),
)
def post_message(
    group_code: GroupCode, request: CreateGroupMessageRequest, actor: Actor, db: Database
) -> GroupMessageResponse:
    """Persist a plain-text message as a current member of an unarchived group."""
    return group_messages.post_message(db, actor, group_code, request.body)
