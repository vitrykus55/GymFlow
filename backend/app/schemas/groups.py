from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.public_codes import (
    GROUP_CODE_PATTERN,
    PUBLIC_CODE_SUFFIX,
    USER_CODE_PATTERN,
    normalize_public_code,
)
from app.models.coaching_group import GroupFormat

GroupCode = Annotated[
    str, StringConstraints(pattern=GROUP_CODE_PATTERN), BeforeValidator(normalize_public_code)
]
UserCode = Annotated[
    str, StringConstraints(pattern=USER_CODE_PATTERN), BeforeValidator(normalize_public_code)
]
DiscoveryCode = Annotated[
    str,
    StringConstraints(pattern=rf"^(usr|grp)_{PUBLIC_CODE_SUFFIX}$"),
    BeforeValidator(normalize_public_code),
]


def validate_database_text(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Text cannot contain a null character.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Text must contain valid Unicode characters.") from exc
    return value


def _validate_password(value: SecretStr) -> SecretStr:
    password = value.get_secret_value()
    if not password.strip():
        raise ValueError("Password cannot be blank.")
    validate_database_text(password)
    return value


GroupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
GroupName = Annotated[GroupName, AfterValidator(validate_database_text)]
GroupDescription = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=1000),
    AfterValidator(validate_database_text),
]
GroupPassword = Annotated[
    SecretStr, Field(min_length=8, max_length=128), AfterValidator(_validate_password)
]


class GroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateGroupRequest(GroupRequest):
    name: GroupName
    description: GroupDescription | None = None
    format: GroupFormat
    password: GroupPassword


class UpdateGroupRequest(GroupRequest):
    name: GroupName | None = None
    description: GroupDescription | None = None
    password: GroupPassword | None = None

    @field_validator("name", "password")
    @classmethod
    def reject_null(cls, value: str | SecretStr | None) -> str | SecretStr:
        if value is None:
            raise ValueError("This field cannot be null.")
        return value

    @model_validator(mode="after")
    def require_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Provide at least one group field.")
        return self


class JoinGroupRequest(GroupRequest):
    password: GroupPassword


class ChangeManagerRequest(GroupRequest):
    is_manager: bool = Field(strict=True)


class TransferOwnershipRequest(GroupRequest):
    user_code: UserCode


class GroupRole(StrEnum):
    OWNER = "owner"
    MANAGER = "manager"
    MEMBER = "member"


class PublicUserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_code: str
    first_name: str
    last_name: str


class GroupCard(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_code: str
    name: str
    description: str | None
    format: GroupFormat
    owner: PublicUserSummary


class GroupDiscoveryCard(GroupCard):
    can_join: bool


class GroupPermissions(BaseModel):
    can_edit: bool
    can_rotate_password: bool
    can_invite: bool
    can_manage_members: bool
    can_delegate: bool
    can_transfer_ownership: bool
    can_archive: bool
    can_leave: bool
    can_send_message: bool


class GroupDetail(GroupCard):
    role: GroupRole
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
    permissions: GroupPermissions


class GroupMemberPermissions(BaseModel):
    can_remove: bool
    can_grant_manager: bool
    can_revoke_manager: bool
    can_transfer_ownership: bool


class GroupMember(BaseModel):
    user: PublicUserSummary
    role: GroupRole
    joined_at: datetime
    permissions: GroupMemberPermissions


class GroupPage[Item](BaseModel):
    items: list[Item]
    limit: int
    offset: int
    has_more: bool


class GroupErrorResponse(BaseModel):
    detail: str
