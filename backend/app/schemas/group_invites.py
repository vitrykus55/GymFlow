from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.coaching_group import GroupFormat
from app.models.group_invite import GroupInviteState
from app.schemas.groups import GroupRequest, PublicUserSummary, UserCode


class CreateGroupInviteRequest(GroupRequest):
    user_code: UserCode


class InvitedGroupSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_code: str
    name: str
    format: GroupFormat


class GroupInviteResponse(BaseModel):
    id: int
    group: InvitedGroupSummary
    sender: PublicUserSummary
    recipient: PublicUserSummary
    state: GroupInviteState
    created_at: datetime
    expires_at: datetime
    resolved_at: datetime | None
