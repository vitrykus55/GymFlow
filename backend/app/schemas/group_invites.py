from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.coaching_group import GroupFormat
from app.models.group_invite import GroupInviteState
from app.schemas.groups import (
    EXAMPLE_GROUP_CODE,
    EXAMPLE_USER_CODE,
    GroupRequest,
    PublicUserSummary,
    UserCode,
)


class CreateGroupInviteRequest(GroupRequest):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"user_code": "usr_b94a22890c91404a958beb73353bc857"}]}
    )

    user_code: UserCode


class InvitedGroupSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_code: str
    name: str
    format: GroupFormat


class GroupInviteResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": 18,
                    "group": {
                        "public_code": EXAMPLE_GROUP_CODE,
                        "name": "Pull-up practice",
                        "format": "group",
                    },
                    "sender": {
                        "public_code": EXAMPLE_USER_CODE,
                        "first_name": "Ada",
                        "last_name": "Lovelace",
                    },
                    "recipient": {
                        "public_code": "usr_b94a22890c91404a958beb73353bc857",
                        "first_name": "Grace",
                        "last_name": "Hopper",
                    },
                    "state": "pending",
                    "created_at": "2026-12-09T12:00:00Z",
                    "expires_at": "2026-12-16T12:00:00Z",
                    "resolved_at": None,
                }
            ]
        }
    )

    id: int
    group: InvitedGroupSummary
    sender: PublicUserSummary
    recipient: PublicUserSummary
    state: GroupInviteState
    created_at: datetime
    expires_at: datetime
    resolved_at: datetime | None
