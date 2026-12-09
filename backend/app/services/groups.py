from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.public_codes import PUBLIC_CODE_ATTEMPTS, is_unique_violation, new_group_code
from app.core.security import hash_password
from app.models.coaching_group import (
    GROUP_CODE_UNIQUE,
    CoachingGroup,
    GroupFormat,
    GroupMembership,
)
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.groups import (
    CreateGroupRequest,
    GroupCard,
    GroupDetail,
    GroupDiscoveryCard,
    GroupPage,
    GroupPermissions,
    GroupRole,
)
from app.services.memberships import has_active_coach_membership


class GroupError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def is_entitled_coach(db: Session, user: User, *, now: datetime | None = None) -> bool:
    return (
        user.is_active
        and user.role == UserRole.COACH
        and has_active_coach_membership(db, user_id=user.id, now=now)
    )


def member_role(group: CoachingGroup, membership: GroupMembership) -> GroupRole:
    if membership.user_id == group.owner_id:
        return GroupRole.OWNER
    return GroupRole.MANAGER if membership.is_manager else GroupRole.MEMBER


@dataclass(frozen=True)
class GroupAccess:
    group: CoachingGroup
    membership: GroupMembership
    entitled: bool

    @property
    def role(self) -> GroupRole:
        return member_role(self.group, self.membership)

    @property
    def permissions(self) -> GroupPermissions:
        is_owner = self.role == GroupRole.OWNER
        is_open = self.group.archived_at is None
        can_manage = is_open and self.entitled and self.role in (GroupRole.OWNER, GroupRole.MANAGER)
        can_delegate = can_manage and is_owner and self.group.format == GroupFormat.GROUP
        return GroupPermissions(
            can_edit=can_manage,
            can_rotate_password=can_manage,
            can_invite=can_manage,
            can_manage_members=can_manage,
            can_delegate=can_delegate,
            can_transfer_ownership=can_delegate,
            can_archive=is_open and is_owner,
            can_leave=not is_owner,
            can_send_message=is_open,
        )

    def detail(self) -> GroupDetail:
        card = GroupCard.model_validate(self.group)
        return GroupDetail(
            **card.model_dump(),
            role=self.role,
            archived_at=self.group.archived_at,
            created_at=self.group.created_at,
            updated_at=self.group.updated_at,
            permissions=self.permissions,
        )


def create_group(db: Session, actor: User, request: CreateGroupRequest) -> GroupDetail:
    if not is_entitled_coach(db, actor):
        raise GroupError(403, "An active Coach Membership and coach role are required.")
    password_hash = hash_password(request.password.get_secret_value())
    for attempt in range(1, PUBLIC_CODE_ATTEMPTS + 1):
        group = CoachingGroup(
            public_code=new_group_code(),
            owner_id=actor.id,
            owner=actor,
            name=request.name,
            description=request.description,
            format=request.format,
            password_hash=password_hash,
        )
        try:
            db.add(group)
            db.flush()
            membership = GroupMembership(group_id=group.id, user_id=actor.id, is_manager=False)
            db.add(membership)
            db.flush()
            result = GroupAccess(group, membership, entitled=True).detail()
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            if attempt == PUBLIC_CODE_ATTEMPTS or not is_unique_violation(exc, GROUP_CODE_UNIQUE):
                raise
        except Exception:
            db.rollback()
            raise
        else:
            return result


def load_group(db: Session, code: str, *, write: bool = False) -> CoachingGroup:
    """Lock the group before a private authorization check or any mutation."""
    group = db.scalar(
        select(CoachingGroup)
        .where(CoachingGroup.public_code == code)
        .with_for_update(read=not write, of=CoachingGroup)
        .execution_options(populate_existing=True)
    )
    if group is None:
        raise GroupError(404, "Group not found.")
    return group


def active_membership(db: Session, group_id: int, user_id: int) -> GroupMembership | None:
    return db.scalar(
        select(GroupMembership).where(
            GroupMembership.group_id == group_id,
            GroupMembership.user_id == user_id,
            GroupMembership.left_at.is_(None),
        )
    )


def load_group_access(db: Session, code: str, actor: User, *, write: bool = False) -> GroupAccess:
    group = load_group(db, code, write=write)
    membership = active_membership(db, group.id, actor.id)
    if membership is None:
        raise GroupError(404, "Group not found.")
    return GroupAccess(group, membership, is_entitled_coach(db, actor))


def list_my_groups(db: Session, actor: User, limit: int, offset: int) -> GroupPage[GroupDetail]:
    entitled = is_entitled_coach(db, actor)
    rows = db.execute(
        select(CoachingGroup, GroupMembership)
        .join(GroupMembership, GroupMembership.group_id == CoachingGroup.id)
        .options(joinedload(CoachingGroup.owner))
        .where(GroupMembership.user_id == actor.id, GroupMembership.left_at.is_(None))
        .order_by(CoachingGroup.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return GroupPage[GroupDetail](
        items=[GroupAccess(group, member, entitled).detail() for group, member in rows[:limit]],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )


def discover_groups(
    db: Session, actor: User, code: str, limit: int, offset: int
) -> GroupPage[GroupDiscoveryCard]:
    caller_is_member = _active_members_in_group().where(GroupMembership.user_id == actor.id)
    has_participant = _active_members_in_group().where(
        GroupMembership.user_id != CoachingGroup.owner_id
    )
    query = (
        select(CoachingGroup, caller_is_member.exists(), has_participant.exists())
        .options(joinedload(CoachingGroup.owner))
        .where(CoachingGroup.archived_at.is_(None))
        .order_by(CoachingGroup.id)
        .offset(offset)
        .limit(limit + 1)
    )
    if code.startswith("grp_"):
        query = query.where(CoachingGroup.public_code == code)
    else:
        coach = db.scalar(
            select(User).where(
                User.public_code == code,
                User.is_active.is_(True),
                User.role == UserRole.COACH,
            )
        )
        if coach is None:
            return GroupPage[GroupDiscoveryCard](
                items=[], limit=limit, offset=offset, has_more=False
            )
        owned = CoachingGroup.owner_id == coach.id
        if is_entitled_coach(db, coach):
            manages = _active_members_in_group().where(
                GroupMembership.user_id == coach.id, GroupMembership.is_manager.is_(True)
            )
            query = query.where(
                or_(owned, and_(CoachingGroup.format == GroupFormat.GROUP, manages.exists()))
            )
        else:
            query = query.where(owned)

    rows = db.execute(query).all()
    return GroupPage[GroupDiscoveryCard](
        items=[
            GroupDiscoveryCard(
                **GroupCard.model_validate(group).model_dump(),
                can_join=not already_member and (group.format == GroupFormat.GROUP or not full),
            )
            for group, already_member, full in rows[:limit]
        ],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )


def _active_members_in_group():
    return select(GroupMembership.id).where(
        GroupMembership.group_id == CoachingGroup.id, GroupMembership.left_at.is_(None)
    )
