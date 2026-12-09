from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from app.schemas.groups import GroupRequest, PublicUserSummary, validate_database_text


class CreateGroupMessageRequest(GroupRequest):
    body: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=4000),
        AfterValidator(validate_database_text),
    ]


class GroupMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: Annotated[datetime, AfterValidator(lambda value: value.astimezone(UTC))]
    body: str
    author: PublicUserSummary


class GroupMessagePage(BaseModel):
    items: list[GroupMessageResponse]
    limit: int
    has_more: bool
