from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from threading import Barrier, Lock
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select, text, update

from app.main import app
from app.models import CoachingGroup, GroupInvite, GroupMembership, Membership
from app.models.enums import MembershipStatus
from app.models.group_invite import GroupInviteState
from app.services import groups

if TYPE_CHECKING:
    from tests.group_helpers import GroupTestHarness

pytest_plugins = ("tests.group_helpers",)
pytestmark = pytest.mark.integration
GROUPS = "/api/v1/groups"
INVITES = "/api/v1/group-invites"
ME = "/api/v1/users/me"


def test_creation_and_exact_discovery(groups_api: GroupTestHarness) -> None:
    h = groups_api
    owner = h.new_user(coach=True)
    other_coach = h.new_user(coach=True)
    client = h.new_user()
    assert h.client.get(GROUPS + "/search", params={"code": owner.public_code}).status_code == 401
    assert (
        h.client.post(
            GROUPS,
            headers=h.auth(client),
            json={"name": "Training", "format": "group", "password": h.password},
        ).status_code
        == 403
    )
    first = h.create(owner)
    second = h.create(owner, "individual")
    other = h.create(other_coach)
    assert h.join(owner, other["public_code"]).status_code == 200
    assert first["owner"] == {
        "public_code": owner.public_code,
        "first_name": owner.first_name,
        "last_name": owner.last_name,
    }
    assert first["role"] == "owner" and first["permissions"]["can_invite"]
    assert client.id != owner.id

    def search(**kwargs):
        return h.client.get(GROUPS + "/search", headers=h.auth(client), **kwargs)

    for params in (
        None,
        {"code": ""},
        {"code": "grp_"},
        {"code": "Training"},
        {"code": first["public_code"][:20]},
        [("code", first["public_code"]), ("code", second["public_code"])],
        {"code": first["public_code"], "limit": 101},
        {"code": first["public_code"], "offset": -1},
    ):
        assert search(params=params).status_code == 422
    for code in ("grp_" + "0" * 32, "usr_" + "0" * 32, client.public_code):
        assert search(params={"code": code}).json()["items"] == []
    exact = search(params={"code": "  " + second["public_code"].upper() + "  "}).json()
    assert exact["items"] == [
        {
            "public_code": second["public_code"],
            "name": "Training",
            "description": None,
            "format": "individual",
            "owner": first["owner"],
            "can_join": True,
        }
    ]
    page = search(params={"code": owner.public_code, "limit": 1}).json()
    assert [item["public_code"] for item in page["items"]] == [first["public_code"]]
    assert page["has_more"] and page["offset"] == 0
    page2 = search(params={"code": owner.public_code, "limit": 1, "offset": 1}).json()
    assert [item["public_code"] for item in page2["items"]] == [second["public_code"]]
    assert not page2["has_more"]
    assert h.client.get(ME + "/groups", headers=h.auth(client)).json()["items"] == []
    assert (
        h.client.get(GROUPS + "/" + first["public_code"], headers=h.auth(client)).status_code == 404
    )
    assert (
        h.client.get(
            GROUPS + "/" + first["public_code"] + "/members", headers=h.auth(client)
        ).status_code
        == 404
    )

    assert h.join(client, second["public_code"]).status_code == 200
    assert not search(params={"code": second["public_code"]}).json()["items"][0]["can_join"]
    outsider = h.new_user()
    full = h.client.get(
        GROUPS + "/search", headers=h.auth(outsider), params={"code": second["public_code"]}
    )
    assert not full.json()["items"][0]["can_join"]
    with h.sessions() as db:
        group_ids = db.scalars(
            select(CoachingGroup.id).where(CoachingGroup.owner_id == owner.id)
        ).all()
        owner_memberships = db.scalars(
            select(GroupMembership).where(
                GroupMembership.group_id.in_(group_ids), GroupMembership.user_id == owner.id
            )
        ).all()
        assert len(group_ids) == len(owner_memberships) == 2
        assert all(m.left_at is None and not m.is_manager for m in owner_memberships)


def test_failed_owner_membership_insert_rolls_back_group(groups_api: GroupTestHarness) -> None:
    h = groups_api
    owner = h.new_user(coach=True)
    with h.sessions.begin() as db:
        db.execute(
            text("""
            CREATE FUNCTION reject_test_interval() RETURNS trigger LANGUAGE plpgsql
            AS $$ BEGIN RAISE EXCEPTION 'fixture admission failure'; END; $$;
        """)
        )
        db.execute(
            text("""
            CREATE TRIGGER reject_test_interval BEFORE INSERT ON group_memberships
            FOR EACH ROW EXECUTE FUNCTION reject_test_interval();
        """)
        )
    with TestClient(app, raise_server_exceptions=False) as failing_client:
        response = failing_client.post(
            GROUPS,
            headers=h.auth(owner),
            json={"name": "Rollback", "format": "group", "password": h.password},
        )
    assert response.status_code == 500
    with h.sessions() as db:
        assert db.scalar(select(func.count()).select_from(CoachingGroup)) == 0
        assert db.scalar(select(func.count()).select_from(GroupMembership)) == 0


def test_group_public_code_collision_retries(
    groups_api: GroupTestHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = groups_api
    owner = h.new_user(coach=True)
    first = h.create(owner)
    group_codes = iter([first["public_code"], f"grp_{token_hex(16)}"])
    monkeypatch.setattr(groups, "new_group_code", lambda: next(group_codes))
    assert h.create(owner)["public_code"] != first["public_code"]
    with h.sessions() as db:
        assert db.scalar(select(func.count()).select_from(CoachingGroup)) == 2
        assert db.scalar(select(func.count()).select_from(GroupMembership)) == 2


def test_individual_password_rotation_and_membership_history(groups_api: GroupTestHarness) -> None:
    h = groups_api
    owner, student = h.new_user(coach=True), h.new_user(coach=True)
    other = h.new_user()
    group = h.create(owner, "individual")
    code = group["public_code"]
    path = f"{GROUPS}/{code}"
    rotate_to = token_hex(12)
    malformed_password = token_hex(2)
    invalid = h.client.post(
        path + "/join", headers=h.auth(student), json={"password": malformed_password}
    )
    assert invalid.status_code == 422 and malformed_password not in invalid.text
    assert (
        h.client.post(
            path + "/join", headers=h.auth(student), json={"password": token_hex(12)}
        ).status_code
        == 403
    )
    join = h.join(student, code)
    assert join.status_code == 200 and join.json()["role"] == "member"
    assert h.join(student, code).status_code == 409
    assert h.join(other, code).status_code == 409
    assert h.client.post(path + "/leave", headers=h.auth(owner)).status_code == 409
    assert (
        h.client.patch(
            path + "/members/" + student.public_code,
            headers=h.auth(owner),
            json={"is_manager": True},
        ).status_code
        == 403
    )
    assert (
        h.client.post(
            path + "/transfer-ownership",
            headers=h.auth(owner),
            json={"user_code": student.public_code},
        ).status_code
        == 403
    )
    assert h.client.patch(path, headers=h.auth(owner), json={"format": "group"}).status_code == 422
    patched = h.client.patch(
        path,
        headers=h.auth(owner),
        json={"name": "  Revised  ", "description": "  Practice ", "password": rotate_to},
    )
    assert patched.status_code == 200 and patched.json()["name"] == "Revised"
    assert patched.json()["description"] == "Practice" and rotate_to not in patched.text
    assert h.client.get(path, headers=h.auth(student)).status_code == 200
    assert h.client.post(path + "/leave", headers=h.auth(student)).status_code == 204
    assert h.client.get(path, headers=h.auth(student)).status_code == 404
    assert h.join(student, code).status_code == 403
    assert (
        h.client.post(
            path + "/join", headers=h.auth(student), json={"password": rotate_to}
        ).status_code
        == 200
    )
    assert (
        h.client.delete(path + "/members/" + student.public_code, headers=h.auth(owner)).status_code
        == 204
    )
    assert (
        h.client.post(
            path + "/join", headers=h.auth(other), json={"password": rotate_to}
        ).status_code
        == 200
    )
    with h.sessions() as db:
        intervals = db.scalars(
            select(GroupMembership)
            .where(GroupMembership.user_id == student.id)
            .order_by(GroupMembership.id)
        ).all()
        assert len(intervals) == 2
        assert (
            intervals[0].joined_at
            <= intervals[0].left_at
            <= intervals[1].joined_at
            <= intervals[1].left_at
        )


def test_manager_actions_transfer_and_group_isolation(groups_api: GroupTestHarness) -> None:
    h = groups_api
    owner, manager, peer = [h.new_user(coach=True) for _ in range(3)]
    member = h.new_user()
    group_a, group_b = h.create(owner), h.create(owner)
    code_a, code_b = group_a["public_code"], group_b["public_code"]
    a, b = f"{GROUPS}/{code_a}", f"{GROUPS}/{code_b}"
    for code in (code_a, code_b):
        for user in (manager, peer, member):
            assert h.join(user, code).status_code == 200
    for user in (manager, peer):
        promoted = h.client.patch(
            a + "/members/" + user.public_code, headers=h.auth(owner), json={"is_manager": True}
        )
        assert promoted.status_code == 200 and promoted.json()["role"] == "manager"
    assert (
        h.client.patch(
            a + "/members/" + member.public_code, headers=h.auth(owner), json={"is_manager": True}
        ).status_code
        == 409
    )
    assert h.client.patch(a, headers=h.auth(manager), json={"name": "Managed"}).status_code == 200
    assert h.client.patch(b, headers=h.auth(manager), json={"name": "Forbidden"}).status_code == 403
    roster = h.client.get(a + "/members", headers=h.auth(manager)).json()
    roster_pages = [
        h.client.get(
            a + "/members", headers=h.auth(manager), params={"limit": 2, "offset": offset}
        ).json()
        for offset in (0, 2)
    ]
    assert roster_pages[0]["has_more"] and not roster_pages[1]["has_more"]
    assert roster_pages[0]["items"] + roster_pages[1]["items"] == roster["items"]
    by_code = {card["user"]["public_code"]: card for card in roster["items"]}
    assert by_code[member.public_code]["permissions"]["can_remove"]
    for user in (owner, manager, peer):
        assert not by_code[user.public_code]["permissions"]["can_remove"]
    for target in (owner, peer):
        assert (
            h.client.delete(
                a + "/members/" + target.public_code, headers=h.auth(manager)
            ).status_code
            == 403
        )
    assert (
        h.client.patch(
            a + "/members/" + peer.public_code, headers=h.auth(manager), json={"is_manager": False}
        ).status_code
        == 403
    )
    assert (
        h.client.post(
            a + "/transfer-ownership", headers=h.auth(manager), json={"user_code": peer.public_code}
        ).status_code
        == 403
    )
    assert h.client.post(a + "/archive", headers=h.auth(manager)).status_code == 403
    assert (
        h.client.delete(a + "/members/" + member.public_code, headers=h.auth(manager)).status_code
        == 204
    )
    assert h.client.get(b, headers=h.auth(member)).status_code == 200
    invitation = h.invite(manager, code_a, member)
    assert (
        h.client.delete(f"{INVITES}/{invitation['id']}", headers=h.auth(manager)).status_code == 204
    )
    assert (
        h.client.post(
            b + "/invites", headers=h.auth(manager), json={"user_code": h.new_user().public_code}
        ).status_code
        == 403
    )

    revoked = h.client.patch(
        a + "/members/" + peer.public_code, headers=h.auth(owner), json={"is_manager": False}
    )
    assert revoked.status_code == 200 and revoked.json()["role"] == "member"
    assert h.client.get(a, headers=h.auth(peer)).json()["permissions"]["can_invite"] is False
    transfer = h.client.post(
        a + "/transfer-ownership",
        headers=h.auth(owner),
        json={"user_code": manager.public_code.upper()},
    )
    assert transfer.status_code == 200
    assert transfer.json()["role"] == "manager"
    assert transfer.json()["owner"]["public_code"] == manager.public_code
    assert h.client.get(a, headers=h.auth(manager)).json()["permissions"]["can_archive"]
    with h.sessions() as db:
        records = db.execute(
            select(CoachingGroup.owner_id, GroupMembership)
            .join(
                GroupMembership,
                GroupMembership.group_id == CoachingGroup.id,
            )
            .where(CoachingGroup.public_code == code_a)
        ).all()
        assert len(records) == 4 and {row.owner_id for row in records} == {manager.id}
        roles = {row.GroupMembership.user_id: row.GroupMembership for row in records}
        assert roles[owner.id].is_manager and roles[owner.id].left_at is None
        assert not roles[manager.id].is_manager and roles[manager.id].left_at is None


def _expire(h: GroupTestHarness, user_id: int) -> None:
    with h.sessions.begin() as db:
        db.execute(
            update(Membership)
            .where(
                Membership.user_id == user_id,
                Membership.status == MembershipStatus.ACTIVE,
            )
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )


def test_entitlement_expiry_renewal_and_archival_exception(groups_api: GroupTestHarness) -> None:
    h = groups_api
    owner, manager, student = [h.new_user(coach=True) for _ in range(3)]
    visitor = h.new_user()
    first, second = h.create(owner), h.create(owner)
    a, b = [f"{GROUPS}/{x['public_code']}" for x in (first, second)]
    for user in (manager, student):
        assert h.join(user, first["public_code"]).status_code == 200
    assert (
        h.client.patch(
            a + "/members/" + manager.public_code, headers=h.auth(owner), json={"is_manager": True}
        ).status_code
        == 200
    )

    def discovery(code: str) -> list:
        response = h.client.get(GROUPS + "/search", headers=h.auth(visitor), params={"code": code})
        assert response.status_code == 200
        return [item["public_code"] for item in response.json()["items"]]

    assert discovery(manager.public_code) == [first["public_code"]]
    _expire(h, manager.id)
    assert discovery(manager.public_code) == []
    detail = h.client.get(a, headers=h.auth(manager)).json()
    assert detail["role"] == "manager"
    assert (
        detail["permissions"]["can_send_message"]
        and not detail["permissions"]["can_manage_members"]
    )
    assert h.client.get(a + "/members", headers=h.auth(manager)).status_code == 200
    assert h.client.patch(a, headers=h.auth(manager), json={"name": "Expired"}).status_code == 403
    assert (
        h.client.post(
            a + "/invites", headers=h.auth(manager), json={"user_code": visitor.public_code}
        ).status_code
        == 403
    )
    assert (
        h.client.post(
            a + "/transfer-ownership",
            headers=h.auth(owner),
            json={"user_code": manager.public_code},
        ).status_code
        == 409
    )
    h.renew(manager)
    assert discovery(manager.public_code) == [first["public_code"]]
    assert h.client.get(a, headers=h.auth(manager)).json()["permissions"]["can_invite"]

    _expire(h, student.id)
    assert (
        h.client.patch(
            a + "/members/" + student.public_code, headers=h.auth(owner), json={"is_manager": True}
        ).status_code
        == 409
    )
    _expire(h, owner.id)
    assert discovery(owner.public_code) == [first["public_code"], second["public_code"]]
    expired = h.client.get(a, headers=h.auth(owner)).json()
    assert expired["role"] == "owner" and expired["permissions"]["can_archive"]
    assert not expired["permissions"]["can_invite"]
    assert (
        h.client.post(
            a + "/transfer-ownership",
            headers=h.auth(owner),
            json={"user_code": manager.public_code},
        ).status_code
        == 403
    )
    assert h.client.patch(a, headers=h.auth(owner), json={"name": "Expired"}).status_code == 403
    assert h.client.post(b + "/archive", headers=h.auth(owner)).status_code == 200
    assert discovery(owner.public_code) == [first["public_code"]]
    assert h.client.get(b, headers=h.auth(owner)).status_code == 200
    archived_group = h.client.get(ME + "/groups", headers=h.auth(owner)).json()["items"][1]
    assert archived_group["archived_at"] is not None
    h.renew(owner)
    assert h.client.patch(a, headers=h.auth(owner), json={"name": "Renewed"}).status_code == 200
    assert h.client.patch(b, headers=h.auth(owner), json={"name": "Archived"}).status_code == 409
    assert h.client.post(a + "/archive", headers=h.auth(owner)).status_code == 200
    assert h.client.get(a + "/members", headers=h.auth(student)).status_code == 200
    assert h.client.post(a + "/leave", headers=h.auth(student)).status_code == 204
    assert h.client.get(a + "/members", headers=h.auth(student)).status_code == 404
    assert h.join(visitor, first["public_code"]).status_code == 409


def _expire_invite(h: GroupTestHarness, invite_id: int) -> None:
    now = datetime.now(UTC)
    with h.sessions.begin() as db:
        db.execute(
            update(GroupInvite)
            .where(GroupInvite.id == invite_id)
            .values(
                created_at=now - timedelta(days=8),
                expires_at=now - timedelta(days=1),
            )
        )


def test_invitation_lifecycle_and_permissions(groups_api: GroupTestHarness) -> None:
    h = groups_api
    owner, recipient, other, inactive = (
        h.new_user(coach=True),
        h.new_user(),
        h.new_user(),
        h.new_user(),
    )
    unrelated_owner = h.new_user(coach=True)
    with h.sessions.begin() as db:
        db.get_one(type(inactive), inactive.id).is_active = False
    code = h.create(owner)["public_code"]
    h.create(unrelated_owner)
    path = f"{GROUPS}/{code}/invites"

    pending = h.invite(owner, code, recipient)
    pending_path = f"{INVITES}/{pending['id']}"
    assert pending["state"] == "pending" and pending["group"]["public_code"] == code
    starts = datetime.fromisoformat(pending["created_at"])
    expires = datetime.fromisoformat(pending["expires_at"])
    assert expires - starts == timedelta(days=7)
    assert h.client.delete(pending_path, headers=h.auth(unrelated_owner)).status_code == 404
    assert h.client.post(pending_path + "/accept", headers=h.auth(other)).status_code == 404
    assert h.client.post(pending_path + "/decline", headers=h.auth(owner)).status_code == 404
    assert h.client.get(path, headers=h.auth(recipient)).status_code == 404
    assert (
        h.client.post(
            path, headers=h.auth(owner), json={"user_code": inactive.public_code}
        ).status_code
        == 404
    )
    assert (
        h.client.post(
            path, headers=h.auth(owner), json={"user_code": recipient.public_code}
        ).status_code
        == 409
    )
    assert h.client.get(ME + "/group-invites", headers=h.auth(other)).json()["items"] == []

    _expire_invite(h, pending["id"])
    expired = h.client.get(ME + "/group-invites", headers=h.auth(recipient)).json()["items"][0]
    assert expired["state"] == "expired" and expired["resolved_at"] == expired["expires_at"]
    assert h.client.post(pending_path + "/accept", headers=h.auth(recipient)).status_code == 409
    declined_invite = h.invite(owner, code, recipient)
    declined_path = f"{INVITES}/{declined_invite['id']}"
    declined = h.client.post(declined_path + "/decline", headers=h.auth(recipient))
    assert declined.status_code == 200 and declined.json()["state"] == "declined"
    assert h.client.post(declined_path + "/accept", headers=h.auth(recipient)).status_code == 409
    revocable = h.invite(owner, code, recipient)
    revoked_path = f"{INVITES}/{revocable['id']}"
    assert h.client.delete(revoked_path, headers=h.auth(owner)).status_code == 204
    assert h.client.delete(revoked_path, headers=h.auth(owner)).status_code == 409
    assert h.client.post(revoked_path + "/accept", headers=h.auth(recipient)).status_code == 409
    accepted = h.invite(owner, code, recipient)
    accepted_path = f"{INVITES}/{accepted['id']}/accept"
    admission = h.client.post(accepted_path, headers=h.auth(recipient))
    assert admission.status_code == 200 and admission.json()["role"] == "member"
    assert h.client.post(accepted_path, headers=h.auth(recipient)).status_code == 409
    assert (
        h.client.post(
            path, headers=h.auth(owner), json={"user_code": recipient.public_code}
        ).status_code
        == 409
    )
    assert h.client.get(path, headers=h.auth(recipient)).status_code == 403
    assert h.client.post(f"{GROUPS}/{code}/leave", headers=h.auth(recipient)).status_code == 204
    assert h.client.post(accepted_path, headers=h.auth(recipient)).status_code == 409

    via_password = h.invite(owner, code, recipient)
    assert h.join(recipient, code).status_code == 200
    management_page = h.client.get(path, headers=h.auth(owner), params={"limit": 2}).json()
    assert management_page["has_more"]
    assert [row["id"] for row in management_page["items"]] == [via_password["id"], accepted["id"]]
    assert all(row["state"] == "accepted" for row in management_page["items"])
    inbox = h.client.get(
        ME + "/group-invites", headers=h.auth(recipient), params={"limit": 2, "offset": 2}
    ).json()
    assert [row["state"] for row in inbox["items"]] == ["revoked", "declined"]
    assert (
        h.client.get(
            ME + "/group-invites", headers=h.auth(recipient), params={"limit": 101}
        ).status_code
        == 422
    )

    archived = h.invite(owner, code, other)
    assert h.client.post(f"{GROUPS}/{code}/archive", headers=h.auth(owner)).status_code == 200
    assert (
        h.client.post(f"{INVITES}/{archived['id']}/accept", headers=h.auth(other)).status_code
        == 409
    )
    assert h.client.get(path, headers=h.auth(owner)).status_code == 409
    assert (
        h.client.get(ME + "/group-invites", headers=h.auth(other)).json()["items"][0]["state"]
        == "revoked"
    )
    with h.sessions() as db:
        records = db.scalars(select(GroupInvite).order_by(GroupInvite.id)).all()
        assert [x.state for x in records] == [
            GroupInviteState.EXPIRED,
            GroupInviteState.DECLINED,
            GroupInviteState.REVOKED,
            GroupInviteState.ACCEPTED,
            GroupInviteState.ACCEPTED,
            GroupInviteState.REVOKED,
        ]
        assert all(x.resolved_at is not None for x in records)


def _race(monkeypatch: pytest.MonkeyPatch, code: str, *calls: Callable[[], Response]) -> list[int]:
    """Make both requests reach group locking with distinct open transactions."""
    barrier = Barrier(len(calls))
    pids: set[int] = set()
    pid_lock = Lock()
    original = groups.load_group

    def simultaneous(db, group_code, *, write=False):
        if group_code == code and write:
            pid = db.scalar(text("SELECT pg_backend_pid()"))
            with pid_lock:
                pids.add(pid)
            barrier.wait(timeout=10)
        return original(db, group_code, write=write)

    with monkeypatch.context() as patch:
        patch.setattr(groups, "load_group", simultaneous)
        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            futures = [pool.submit(call) for call in calls]
            statuses = [future.result(timeout=15).status_code for future in futures]
    assert len(pids) == len(calls)
    return statuses


def test_password_join_races_invite_for_last_individual_place(
    groups_api: GroupTestHarness, monkeypatch: pytest.MonkeyPatch, record_property
) -> None:
    h = groups_api
    owner, password_member, invite_member = h.new_user(coach=True), h.new_user(), h.new_user()
    code = h.create(owner, "individual")["public_code"]
    invite = h.invite(owner, code, invite_member)
    password_status, invite_status = _race(
        monkeypatch,
        code,
        lambda: h.join(password_member, code),
        lambda: h.client.post(f"{INVITES}/{invite['id']}/accept", headers=h.auth(invite_member)),
    )
    assert sorted([password_status, invite_status]) == [200, 409]
    with h.sessions() as db:
        rows = db.scalars(select(GroupMembership)).all()
        assert len(rows) == 2 and all(row.left_at is None for row in rows)
        winner = password_member if password_status == 200 else invite_member
        assert {row.user_id for row in rows} == {owner.id, winner.id}
        expected = (
            GroupInviteState.ACCEPTED if winner is invite_member else GroupInviteState.PENDING
        )
        assert db.get_one(GroupInvite, invite["id"]).state == expected
        record_property("active_memberships", len(rows))
        record_property("invitation_state", expected.value)


def test_duplicate_joins_race_in_separate_transactions(
    groups_api: GroupTestHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = groups_api
    owner, member = h.new_user(coach=True), h.new_user()
    code = h.create(owner)["public_code"]
    assert sorted(
        _race(monkeypatch, code, lambda: h.join(member, code), lambda: h.join(member, code))
    ) == [200, 409]
    with h.sessions() as db:
        rows = db.scalars(select(GroupMembership)).all()
        assert len(rows) == 2 and all(row.left_at is None for row in rows)
        assert sorted(row.user_id for row in rows) == [owner.id, member.id]


def test_accept_and_revoke_serialize(
    groups_api: GroupTestHarness, monkeypatch: pytest.MonkeyPatch, record_property
) -> None:
    h = groups_api
    owner, recipient = h.new_user(coach=True), h.new_user()
    code = h.create(owner)["public_code"]
    invite = h.invite(owner, code, recipient)
    path = f"{INVITES}/{invite['id']}"
    accept, revoke = _race(
        monkeypatch,
        code,
        lambda: h.client.post(path + "/accept", headers=h.auth(recipient)),
        lambda: h.client.delete(path, headers=h.auth(owner)),
    )
    assert (accept, revoke) in [(200, 409), (409, 204)]
    with h.sessions() as db:
        rows = db.scalars(select(GroupMembership)).all()
        assert all(row.left_at is None for row in rows)
        assert len(rows) == (2 if accept == 200 else 1)
        assert (recipient.id in {row.user_id for row in rows}) == (accept == 200)
        resolved = db.get_one(GroupInvite, invite["id"])
        assert resolved.resolved_at is not None
        assert resolved.state == (
            GroupInviteState.ACCEPTED if accept == 200 else GroupInviteState.REVOKED
        )
        record_property("active_memberships", len(rows))
        record_property("invitation_state", resolved.state.value)
