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
from pydantic.json_schema import SkipJsonSchema

from app.core.public_codes import (
    GROUP_CODE_PATTERN,
    PUBLIC_CODE_SUFFIX,
    USER_CODE_PATTERN,
    normalize_public_code,
)
from app.models.coaching_group import GroupFormat

EXAMPLE_GROUP_CODE = "grp_4af18cdc782e4d97801e3446b7b31f5c"
EXAMPLE_USER_CODE = "usr_14f2089aa36d4e1a8b0213f498ae60bc"
_EXAMPLE_OWNER = {
    "public_code": EXAMPLE_USER_CODE,
    "first_name": "Ada",
    "last_name": "Lovelace",
}
_EXAMPLE_GROUP = {
    "public_code": EXAMPLE_GROUP_CODE,
    "name": "Pull-up practice",
    "description": "Small group coaching",
    "format": "group",
    "owner": _EXAMPLE_OWNER,
}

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
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": "Pull-up practice",
                    "description": "Small group coaching",
                    "format": "group",
                    "password": "<group-password>",
                }
            ]
        }
    )

    name: GroupName
    description: GroupDescription | None = None
    format: GroupFormat
    password: GroupPassword


class UpdateGroupRequest(GroupRequest):
    model_config = ConfigDict(
        json_schema_extra={
            "minProperties": 1,
            "examples": [{"name": "Pull-up practice"}, {"password": "<new-group-password>"}],
        }
    )

    name: GroupName | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, description="Omit to keep the current name."
    )
    description: GroupDescription | None = Field(
        default=None, description="Send null to clear the description."
    )
    password: GroupPassword | SkipJsonSchema[None] = Field(
        default_factory=lambda: None, description="Omit to keep the current password."
    )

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
    model_config = ConfigDict(json_schema_extra={"examples": [{"password": "<group-password>"}]})

    password: GroupPassword


class ChangeManagerRequest(GroupRequest):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"is_manager": True}, {"is_manager": False}]}
    )

    is_manager: bool = Field(strict=True)


class TransferOwnershipRequest(GroupRequest):
    model_config = ConfigDict(json_schema_extra={"examples": [{"user_code": EXAMPLE_USER_CODE}]})

    user_code: UserCode


class GroupRole(StrEnum):
    OWNER = "owner"
    MANAGER = "manager"
    MEMBER = "member"


class PublicUserSummary(BaseModel):
    model_config = ConfigDict(
        from_attributes=True, json_schema_extra={"examples": [_EXAMPLE_OWNER]}
    )

    public_code: str = Field(
        description="Immutable public user code.",
        json_schema_extra={"pattern": USER_CODE_PATTERN},
    )
    first_name: str
    last_name: str


class GroupCard(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    public_code: str = Field(
        description="Immutable public group code.",
        json_schema_extra={"pattern": GROUP_CODE_PATTERN},
    )
    name: str
    description: str | None
    format: GroupFormat
    owner: PublicUserSummary


class GroupDiscoveryCard(GroupCard):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{**_EXAMPLE_GROUP, "can_join": True}]}
    )

    can_join: bool = Field(description="Whether the caller currently has a place to join.")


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
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    **_EXAMPLE_GROUP,
                    "role": "owner",
                    "archived_at": None,
                    "created_at": "2026-12-09T12:00:00Z",
                    "updated_at": "2026-12-09T12:00:00Z",
                    "permissions": {
                        "can_edit": True,
                        "can_rotate_password": True,
                        "can_invite": True,
                        "can_manage_members": True,
                        "can_delegate": True,
                        "can_transfer_ownership": True,
                        "can_archive": True,
                        "can_leave": False,
                        "can_send_message": True,
                    },
                }
            ]
        }
    )

    role: GroupRole
    archived_at: datetime | None = Field(description="Null while the group is open.")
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
