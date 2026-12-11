from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Select, and_, case, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.public_codes import PUBLIC_CODE_ATTEMPTS, is_unique_violation, new_group_code
from app.core.security import hash_password, verify_password
from app.models.coaching_group import (
    GROUP_CODE_UNIQUE,
    CoachingGroup,
    GroupFormat,
    GroupMembership,
)
from app.models.enums import UserRole
from app.models.group_invite import GroupInvite, GroupInviteState
from app.models.membership import Membership
from app.models.user import User
from app.schemas.groups import (
    CreateGroupRequest,
    GroupCard,
    GroupDetail,
    GroupDiscoveryCard,
    GroupMember,
    GroupMemberPermissions,
    GroupPage,
    GroupPermissions,
    GroupRole,
    JoinGroupRequest,
    PublicUserSummary,
    UpdateGroupRequest,
)
from app.services import recurrence
from app.services.memberships import active_coach_memberships, has_active_coach_membership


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

    def member_permissions(
        self, target: GroupMembership, *, entitled: bool
    ) -> GroupMemberPermissions:
        role = member_role(self.group, target)
        permissions = self.permissions
        eligible = target.user.is_active and target.user.role == UserRole.COACH and entitled
        return GroupMemberPermissions(
            can_remove=permissions.can_manage_members and role == GroupRole.MEMBER,
            can_grant_manager=permissions.can_delegate and eligible and role == GroupRole.MEMBER,
            can_revoke_manager=permissions.can_delegate and role == GroupRole.MANAGER,
            can_transfer_ownership=(
                permissions.can_transfer_ownership and eligible and role != GroupRole.OWNER
            ),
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


def _active_members_in_group() -> Select[tuple[int]]:
    return select(GroupMembership.id).where(
        GroupMembership.group_id == CoachingGroup.id, GroupMembership.left_at.is_(None)
    )


def admit_member(db: Session, group: CoachingGroup, user: User) -> GroupMembership:
    """Open one interval while the caller holds this group's write lock."""
    ensure_open(group)
    if active_membership(db, group.id, user.id) is not None:
        raise GroupError(409, "You are already a group member.")
    if (
        group.format == GroupFormat.INDIVIDUAL
        and db.scalar(
            select(GroupMembership.id)
            .where(
                GroupMembership.group_id == group.id,
                GroupMembership.left_at.is_(None),
                GroupMembership.user_id != group.owner_id,
            )
            .limit(1)
        )
        is not None
    ):
        raise GroupError(409, "The individual group is full.")
    member = GroupMembership(
        group_id=group.id, user_id=user.id, joined_at=datetime.now(UTC), is_manager=False
    )
    db.add(member)
    db.flush()
    return member


def ensure_open(group: CoachingGroup) -> None:
    if group.archived_at is not None:
        raise GroupError(409, "This group is archived.")


def join_group(db: Session, actor: User, code: str, request: JoinGroupRequest) -> GroupDetail:
    group = load_group(db, code, write=True)
    ensure_open(group)
    if not verify_password(request.password.get_secret_value(), group.password_hash):
        raise GroupError(403, "Incorrect group password.")
    member = admit_member(db, group, actor)
    _resolve_pending_invites(
        db, group.id, GroupInviteState.ACCEPTED, member.joined_at, recipient_id=actor.id
    )
    result = GroupAccess(group, member, entitled=False).detail()
    db.commit()
    return result


def leave_group(db: Session, actor: User, code: str) -> None:
    access = load_group_access(db, code, actor, write=True)
    if not access.permissions.can_leave:
        raise GroupError(409, "The owner cannot leave the group.")
    access.membership.left_at = datetime.now(UTC)
    db.commit()


def update_group(db: Session, actor: User, code: str, request: UpdateGroupRequest) -> GroupDetail:
    access = load_group_access(db, code, actor, write=True)
    group = access.group
    ensure_open(group)
    if not access.permissions.can_edit:
        raise GroupError(403, "You cannot edit this group.")
    if request.name is not None:
        group.name = request.name
    if "description" in request.model_fields_set:
        group.description = request.description
    if request.password is not None:
        if not access.permissions.can_rotate_password:
            raise GroupError(403, "You cannot rotate this group's password.")
        group.password_hash = hash_password(request.password.get_secret_value())
    group.updated_at = datetime.now(UTC)
    result = access.detail()
    db.commit()
    return result


def archive_group(db: Session, actor: User, code: str) -> GroupDetail:
    from app.services.program_lifecycle import end_group_assignments

    access = load_group_access(db, code, actor, write=True)
    ensure_open(access.group)
    if not access.permissions.can_archive:
        raise GroupError(403, "Only the owner can archive this group.")
    now = recurrence.now_utc()
    access.group.archived_at = now
    access.group.updated_at = now
    _resolve_pending_invites(db, access.group.id, GroupInviteState.REVOKED, now)
    end_group_assignments(db, access.group.id, now)
    result = access.detail()
    db.commit()
    return result


def _resolve_pending_invites(
    db: Session,
    group_id: int,
    live_state: GroupInviteState,
    now: datetime,
    *,
    recipient_id: int | None = None,
) -> None:
    scope = update(GroupInvite).where(
        GroupInvite.group_id == group_id, GroupInvite.state == GroupInviteState.PENDING
    )
    if recipient_id is not None:
        scope = scope.where(GroupInvite.recipient_id == recipient_id)
    expired = GroupInvite.expires_at <= now
    db.execute(
        scope.values(
            state=case((expired, GroupInviteState.EXPIRED.value), else_=live_state.value),
            resolved_at=case((expired, GroupInvite.expires_at), else_=now),
        )
    )


def list_members(
    db: Session, actor: User, code: str, limit: int, offset: int
) -> GroupPage[GroupMember]:
    access = load_group_access(db, code, actor)
    entitlement = active_coach_memberships().where(Membership.user_id == GroupMembership.user_id)
    rows = db.execute(
        select(GroupMembership, entitlement.exists())
        .options(joinedload(GroupMembership.user))
        .where(GroupMembership.group_id == access.group.id, GroupMembership.left_at.is_(None))
        .order_by(GroupMembership.user_id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return GroupPage[GroupMember](
        items=[_member_summary(access, member, entitled) for member, entitled in rows[:limit]],
        limit=limit,
        offset=offset,
        has_more=len(rows) > limit,
    )


def change_manager(
    db: Session, actor: User, code: str, user_code: str, is_manager: bool
) -> GroupMember:
    access = load_group_access(db, code, actor, write=True)
    ensure_open(access.group)
    if not access.permissions.can_delegate:
        raise GroupError(403, "You cannot delegate management for this group.")
    target = _get_group_member(db, access.group.id, user_code)
    entitled = is_entitled_coach(db, target.user)
    permissions = access.member_permissions(target, entitled=entitled)
    if not (permissions.can_grant_manager if is_manager else permissions.can_revoke_manager):
        raise GroupError(409, "This member is ineligible for the requested role change.")
    target.is_manager = is_manager
    result = _member_summary(access, target, entitled)
    db.commit()
    return result


def remove_member(db: Session, actor: User, code: str, user_code: str) -> None:
    access = load_group_access(db, code, actor, write=True)
    ensure_open(access.group)
    if not access.permissions.can_manage_members:
        raise GroupError(403, "You cannot remove members from this group.")
    target = _get_group_member(db, access.group.id, user_code)
    if not access.member_permissions(target, entitled=False).can_remove:
        raise GroupError(403, "Only ordinary members can be removed.")
    target.left_at = datetime.now(UTC)
    db.commit()


def transfer_ownership(db: Session, actor: User, code: str, user_code: str) -> GroupDetail:
    access = load_group_access(db, code, actor, write=True)
    group = access.group
    ensure_open(group)
    if not access.permissions.can_transfer_ownership:
        raise GroupError(403, "You cannot transfer ownership of this group.")
    target = _get_group_member(db, group.id, user_code)
    entitled = is_entitled_coach(db, target.user)
    if not access.member_permissions(target, entitled=entitled).can_transfer_ownership:
        raise GroupError(409, "This member is ineligible to own the group.")
    access.membership.is_manager = True
    target.is_manager = False
    group.owner_id = target.user_id
    group.owner = target.user
    group.updated_at = datetime.now(UTC)
    result = access.detail()
    db.commit()
    return result


def _member_summary(access: GroupAccess, member: GroupMembership, entitled: bool) -> GroupMember:
    return GroupMember(
        user=PublicUserSummary.model_validate(member.user),
        role=member_role(access.group, member),
        joined_at=member.joined_at,
        permissions=access.member_permissions(member, entitled=entitled),
    )


def _get_group_member(db: Session, group_id: int, code: str) -> GroupMembership:
    member = db.scalar(
        select(GroupMembership)
        .join(GroupMembership.user)
        .options(joinedload(GroupMembership.user))
        .where(
            GroupMembership.group_id == group_id,
            GroupMembership.left_at.is_(None),
            User.public_code == code,
        )
    )
    if member is None:
        raise GroupError(404, "Group member not found.")
    return member
