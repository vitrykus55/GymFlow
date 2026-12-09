from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.group_message import GroupMessage
from app.models.user import User
from app.schemas.group_messages import GroupMessagePage, GroupMessageResponse
from app.services.groups import GroupError, load_group_access


def list_messages(
    db: Session,
    actor: User,
    code: str,
    *,
    limit: int,
    before_id: int | None,
    after_id: int | None,
) -> GroupMessagePage:
    access = load_group_access(db, code, actor)
    query = (
        select(GroupMessage)
        .where(GroupMessage.group_id == access.group.id)
        .options(joinedload(GroupMessage.author))
        .limit(limit + 1)
    )
    if after_id is not None:
        query = query.where(GroupMessage.id > after_id).order_by(GroupMessage.id)
    else:
        if before_id is not None:
            query = query.where(GroupMessage.id < before_id)
        query = query.order_by(GroupMessage.id.desc())
    rows = db.scalars(query).all()
    page = rows[:limit]
    if after_id is None:
        page = page[::-1]
    return GroupMessagePage(
        items=[GroupMessageResponse.model_validate(message) for message in page],
        limit=limit,
        has_more=len(rows) > limit,
    )


def post_message(db: Session, actor: User, code: str, body: str) -> GroupMessageResponse:
    # Take the group write lock before PostgreSQL assigns an ID and keep it through commit.
    access = load_group_access(db, code, actor, write=True)
    if not access.permissions.can_send_message:
        raise GroupError(409, "This group is archived.")
    message = GroupMessage(
        group_id=access.group.id, author=actor, body=body, created_at=datetime.now(UTC)
    )
    db.add(message)
    db.flush()
    result = GroupMessageResponse.model_validate(message)
    db.commit()
    return result
