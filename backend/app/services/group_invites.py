from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, joinedload

from app.models.coaching_group import CoachingGroup
from app.models.group_invite import GroupInvite, GroupInviteState
from app.models.user import User
from app.schemas.group_invites import GroupInviteResponse, InvitedGroupSummary
from app.schemas.groups import GroupDetail, GroupPage, PublicUserSummary
from app.services import groups

INVITE_LIFETIME = timedelta(days=7)


def create_invite(db: Session, actor: User, code: str, user_code: str) -> GroupInviteResponse:
    access = _management_access(db, actor, code, write=True)
    recipient = db.scalar(
        select(User).where(User.public_code == user_code, User.is_active.is_(True))
    )
    if recipient is None:
        raise groups.GroupError(404, "Recipient not found.")
    if groups.active_membership(db, access.group.id, recipient.id) is not None:
        raise groups.GroupError(409, "The recipient is already a group member.")
    now = datetime.now(UTC)
    pending = db.scalar(
        select(GroupInvite).where(
            GroupInvite.group_id == access.group.id,
            GroupInvite.recipient_id == recipient.id,
            GroupInvite.state == GroupInviteState.PENDING,
        )
    )
    if pending is not None:
        if pending.expires_at > now:
            raise groups.GroupError(409, "A pending invitation already exists.")
        pending.state = GroupInviteState.EXPIRED
        pending.resolved_at = pending.expires_at
        db.flush()
    invite = GroupInvite(
        group=access.group,
        sender=actor,
        recipient=recipient,
        state=GroupInviteState.PENDING,
        created_at=now,
        expires_at=now + INVITE_LIFETIME,
    )
    db.add(invite)
    db.flush()
    result = _response(invite, now)
    db.commit()
    return result


def list_group_invites(
    db: Session, actor: User, code: str, limit: int, offset: int
) -> GroupPage[GroupInviteResponse]:
    access = _management_access(db, actor, code, write=False)
    return _list_invites(
        db, select(GroupInvite).where(GroupInvite.group_id == access.group.id), limit, offset
    )


def list_received_invites(
    db: Session, actor: User, limit: int, offset: int
) -> GroupPage[GroupInviteResponse]:
    return _list_invites(
        db, select(GroupInvite).where(GroupInvite.recipient_id == actor.id), limit, offset
    )


def accept_invite(db: Session, actor: User, invite_id: int) -> GroupDetail:
    group, invite = _load_recipient_invite(db, actor, invite_id)
    groups.ensure_open(group)
    now = datetime.now(UTC)
    _require_pending(invite, now)
    member = groups.admit_member(db, group, actor)
    invite.state = GroupInviteState.ACCEPTED
    invite.resolved_at = member.joined_at
    result = groups.GroupAccess(group, member, entitled=False).detail()
    db.commit()
    return result


def decline_invite(db: Session, actor: User, invite_id: int) -> GroupInviteResponse:
    _, invite = _load_recipient_invite(db, actor, invite_id)
    now = datetime.now(UTC)
    _require_pending(invite, now)
    invite.state = GroupInviteState.DECLINED
    invite.resolved_at = now
    result = _response(invite, now)
    db.commit()
    return result


def revoke_invite(db: Session, actor: User, invite_id: int) -> None:
    code = _invite_group_code(db, invite_id)
    try:
        _management_access(db, actor, code, write=True)
    except groups.GroupError as exc:
        if exc.status_code == 404:
            raise groups.GroupError(404, "Invitation not found.") from exc
        raise
    invite = db.get(GroupInvite, invite_id)
    if invite is None:
        raise groups.GroupError(404, "Invitation not found.")
    now = datetime.now(UTC)
    _require_pending(invite, now)
    invite.state = GroupInviteState.REVOKED
    invite.resolved_at = now
    db.commit()


def _management_access(db: Session, actor: User, code: str, *, write: bool) -> groups.GroupAccess:
    access = groups.load_group_access(db, code, actor, write=write)
    groups.ensure_open(access.group)
    if not access.permissions.can_invite:
        raise groups.GroupError(403, "You cannot manage invitations for this group.")
    return access


def _invite_group_code(db: Session, invite_id: int, recipient_id: int | None = None) -> str:
    query = (
        select(CoachingGroup.public_code)
        .join(GroupInvite, GroupInvite.group_id == CoachingGroup.id)
        .where(GroupInvite.id == invite_id)
    )
    if recipient_id is not None:
        query = query.where(GroupInvite.recipient_id == recipient_id)
    code = db.scalar(query)
    if code is None:
        raise groups.GroupError(404, "Invitation not found.")
    return code


def _load_recipient_invite(
    db: Session, actor: User, invite_id: int
) -> tuple[CoachingGroup, GroupInvite]:
    code = _invite_group_code(db, invite_id, recipient_id=actor.id)
    group = groups.load_group(db, code, write=True)
    invite = db.get(GroupInvite, invite_id)
    if invite is None:
        raise groups.GroupError(404, "Invitation not found.")
    return group, invite


def _require_pending(invite: GroupInvite, now: datetime) -> None:
    if invite.state != GroupInviteState.PENDING or invite.expires_at <= now:
        raise groups.GroupError(409, "The invitation is no longer pending.")


def _list_invites(
    db: Session, query: Select[tuple[GroupInvite]], limit: int, offset: int
) -> GroupPage[GroupInviteResponse]:
    now = datetime.now(UTC)
    invites = db.scalars(
        query.options(
            joinedload(GroupInvite.group),
            joinedload(GroupInvite.sender),
            joinedload(GroupInvite.recipient),
        )
        .order_by(GroupInvite.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return GroupPage[GroupInviteResponse](
        items=[_response(invite, now) for invite in invites[:limit]],
        limit=limit,
        offset=offset,
        has_more=len(invites) > limit,
    )


def _response(invite: GroupInvite, now: datetime) -> GroupInviteResponse:
    state, resolved_at = invite.state, invite.resolved_at
    if state == GroupInviteState.PENDING and invite.expires_at <= now:
        state, resolved_at = GroupInviteState.EXPIRED, invite.expires_at
    return GroupInviteResponse(
        id=invite.id,
        group=InvitedGroupSummary.model_validate(invite.group),
        sender=PublicUserSummary.model_validate(invite.sender),
        recipient=PublicUserSummary.model_validate(invite.recipient),
        state=state,
        created_at=invite.created_at,
        expires_at=invite.expires_at,
        resolved_at=resolved_at,
    )
