from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from app.schemas.groups import GroupRequest, PublicUserSummary, validate_database_text

_EXAMPLE_MESSAGE = {
    "id": 18,
    "created_at": "2026-12-09T12:05:00Z",
    "body": "I finished the first set.",
    "author": {
        "public_code": "usr_b94a22890c91404a958beb73353bc857",
        "first_name": "Grace",
        "last_name": "Hopper",
    },
}


class CreateGroupMessageRequest(GroupRequest):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"body": "I finished the first set."}]}
    )

    body: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=4000),
        AfterValidator(validate_database_text),
    ]


class GroupMessageResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True, json_schema_extra={"examples": [_EXAMPLE_MESSAGE]}
    )

    id: int
    created_at: Annotated[datetime, AfterValidator(lambda value: value.astimezone(UTC))]
    body: str
    author: PublicUserSummary


class GroupMessagePage(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"items": [_EXAMPLE_MESSAGE], "limit": 20, "has_more": False}]
        }
    )

    items: list[GroupMessageResponse]
    limit: int
    has_more: bool
