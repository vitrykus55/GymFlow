from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import select, update

from app.models import Membership, PlannedWorkout, ProgramAssignment, ProgramOccurrence
from app.services import groups, recurrence
from app.workout_scheduler import run_generation_pass

if TYPE_CHECKING:
    from app.models import User
    from tests.group_helpers import GroupTestHarness

pytest_plugins = ("tests.group_helpers",)
pytestmark = pytest.mark.integration
API = "/api/v1"
PROGRAMS = f"{API}/workout-programs"
ASSIGNMENTS = f"{API}/program-assignments"
GROUPS = f"{API}/groups"
CALENDAR = f"{API}/calendar"


@dataclass
class GroupProgramClock:
    midnight: datetime
    now: datetime

    def at(self, hour: int = 0, minute: int = 0, *, day: int = 0) -> datetime:
        return self.midnight + timedelta(days=day, hours=hour, minutes=minute)


@pytest.fixture
def group_program_clock(monkeypatch: pytest.MonkeyPatch) -> GroupProgramClock:
    now = datetime.now(UTC)
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    clock = GroupProgramClock(midnight, midnight)

    class GroupDateTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            return clock.now.astimezone(tz)

    monkeypatch.setattr(recurrence, "now_utc", lambda: clock.now)
    monkeypatch.setattr(groups, "datetime", GroupDateTime)
    return clock


def _item(title: str, time: str, *, day: int = 1, duration: int = 60) -> dict:
    return {
        "day": day,
        "title": title,
        "description": f"{title} notes",
        "local_start": time,
        "duration_minutes": duration,
    }


def _program(h: GroupTestHarness, user: User, cycle_days: int, items: list[dict]) -> str:
    response = h.client.post(
        PROGRAMS,
        headers=h.auth(user),
        json={"name": "Strength program", "cycle_days": cycle_days, "items": items},
    )
    assert response.status_code == 201, response.json()
    return response.json()["public_code"]


def _activation(program: str, group: str, clock: GroupProgramClock) -> dict:
    return {
        "program_code": program,
        "group_code": group,
        "anchor_date": clock.midnight.date().isoformat(),
        "time_zone": "UTC",
    }


def _assignment(
    h: GroupTestHarness, user: User, program: str, group: str, clock: GroupProgramClock
) -> dict:
    response = h.client.post(
        ASSIGNMENTS, headers=h.auth(user), json=_activation(program, group, clock)
    )
    assert response.status_code == 201, response.json()
    result = response.json()
    assert result["target"] == {"kind": "group", "group_code": group, "group_name": "Training"}
    assert result["assigned_by_user_id"] == user.id
    return result


def _events(h: GroupTestHarness, user: User, clock: GroupProgramClock) -> list[dict]:
    result = h.client.get(
        f"{CALENDAR}/events",
        headers=h.auth(user),
        params={"from": clock.at().isoformat(), "to": clock.at(day=8).isoformat()},
    )
    assert result.status_code == 200, result.json()
    return result.json()


def _move(
    h: GroupTestHarness, user: User, workout_id: int, start: datetime, end: datetime, **fields: str
) -> dict:
    response = h.client.patch(
        f"{CALENDAR}/workouts/{workout_id}",
        headers=h.auth(user),
        json={"starts_at": start.isoformat(), "ends_at": end.isoformat(), **fields},
    )
    assert response.status_code == 200, response.json()
    return response.json()


def _expiry(h: GroupTestHarness, user: User, expires_at: datetime) -> None:
    with h.sessions.begin() as db:
        db.execute(
            update(Membership).where(Membership.user_id == user.id).values(expires_at=expires_at)
        )


def test_group_schedules_share_workout_ids_and_follow_current_management(
    groups_api: GroupTestHarness, group_program_clock: GroupProgramClock
) -> None:
    h, clock = groups_api, group_program_clock
    author, manager, ordinary_coach = [h.new_user(coach=True) for _ in range(3)]
    member = h.new_user()
    for coach in (author, manager, ordinary_coach):
        _expiry(h, coach, clock.at(day=10))
    a, b = [h.create(author)["public_code"] for _ in range(2)]
    path_a = f"{GROUPS}/{a}"
    for group_code in (a, b):
        for user in (manager, ordinary_coach, member):
            assert h.join(user, group_code).status_code == 200
    change_manager = h.client.patch(
        f"{path_a}/members/{manager.public_code}",
        headers=h.auth(author),
        json={"is_manager": True},
    )
    assert change_manager.status_code == 200
    assert change_manager.json()["role"] == "manager"

    pattern = [_item("Strength", "10:00"), _item("Intervals", "11:00", day=2)]
    template = _program(h, author, 3, pattern)
    ordinary_template = _program(h, ordinary_coach, 3, pattern)
    assert (
        h.client.post(
            ASSIGNMENTS,
            headers=h.auth(ordinary_coach),
            json=_activation(ordinary_template, a, clock),
        ).status_code
        == 403
    )
    assignment_a = _assignment(h, author, template, a, clock)
    assignment_b = _assignment(h, author, template, b, clock)
    id_a, id_b = assignment_a["id"], assignment_b["id"]
    assert id_a != id_b
    assert (
        h.client.post(
            ASSIGNMENTS, headers=h.auth(author), json=_activation(template, a, clock)
        ).status_code
        == 409
    )
    assert h.client.get(f"{PROGRAMS}/{template}", headers=h.auth(manager)).status_code == 404
    page_a = h.client.get(
        f"{path_a}/program-assignments",
        headers=h.auth(member),
        params={"limit": 1, "status": "active"},
    )
    assert page_a.status_code == 200
    assert not page_a.json()["has_more"]
    assert page_a.json()["items"][0]["id"] == id_a
    assert page_a.json()["items"][0]["permissions"] == {"can_manage": False}
    both = h.client.get(ASSIGNMENTS, headers=h.auth(member))
    assert [a["id"] for a in both.json()["items"]] == [id_a, id_b]

    before_a, before_b = [
        event for event in _events(h, manager, clock) if event["title"] == "Strength"
    ]
    assert before_a["program"]["assignment_id"] == id_a and before_a["can_edit"]
    assert before_b["program"]["assignment_id"] == id_b and not before_b["can_edit"]
    for event, actor in ((before_a, ordinary_coach), (before_a, member), (before_b, manager)):
        path = f"{CALENDAR}/workouts/{event['id']}"
        assert (
            h.client.patch(path, headers=h.auth(actor), json={"title": "Forbidden"}).status_code
            == 403
        )
        assert h.client.delete(path, headers=h.auth(actor)).status_code == 403
    workout_a, workout_b = before_a["id"], before_b["id"]
    moved = _move(h, manager, workout_a, clock.at(15), clock.at(16))
    assert moved["id"] == workout_a and moved["program"]["overrides"]["time"]
    member_events = {event["id"]: event for event in _events(h, member, clock)}
    assert len(member_events) == 4
    assert member_events[workout_a]["starts_at"] == moved["starts_at"]
    assert member_events[workout_a]["program"]["group_code"] == a
    assert not member_events[workout_a]["can_edit"] and not member_events[workout_a]["can_delete"]
    assert member_events[workout_b]["starts_at"] == before_b["starts_at"]
    with h.sessions() as db:
        row_a, row_b = db.get(PlannedWorkout, workout_a), db.get(PlannedWorkout, workout_b)
        assert row_a.starts_at == clock.at(15) and row_b.starts_at == clock.at(10)
        assert row_a.created_by_user_id == row_b.created_by_user_id == author.id
        assert row_a.occurrence.assignment_id == id_a and row_b.occurrence.assignment_id == id_b
    read_a = f"{ASSIGNMENTS}/{id_a}"
    edited = h.client.put(
        read_a,
        headers=h.auth(manager),
        json={
            "expected_version": 1,
            "name": "Group A strength",
            "description": None,
            "cycle_days": 3,
            "items": assignment_a["items"],
        },
    )
    assert edited.status_code == 200 and edited.json()["version"] == 2
    assert h.client.get(read_a, headers=h.auth(member)).json()["name"] == "Group A strength"
    assert (
        h.client.get(f"{ASSIGNMENTS}/{id_b}", headers=h.auth(member)).json()["name"]
        == "Strength program"
    )
    assert (
        h.client.get(f"{PROGRAMS}/{template}", headers=h.auth(author)).json()["name"]
        == "Strength program"
    )

    transferred = h.client.post(
        f"{path_a}/transfer-ownership",
        headers=h.auth(author),
        json={"user_code": manager.public_code},
    )
    assert transferred.status_code == 200
    assert transferred.json()["owner"]["public_code"] == manager.public_code
    expiry = clock.at(day=1)
    _expiry(h, manager, expiry)
    clock.now = expiry - timedelta(microseconds=1)
    assert h.client.get(read_a, headers=h.auth(manager)).json()["permissions"]["can_manage"]
    clock.now = expiry
    manager_view = h.client.get(read_a, headers=h.auth(manager))
    assert manager_view.status_code == 200
    assert manager_view.json()["permissions"] == {"can_manage": False}
    assert (
        h.client.get(f"{CALENDAR}/workouts/{workout_a}", headers=h.auth(manager)).json()["can_edit"]
        is False
    )
    assert (
        h.client.post(
            f"{read_a}/shift", headers=h.auth(manager), json={"days": 1, "expected_version": 2}
        ).status_code
        == 403
    )
    assert (
        h.client.patch(
            f"{CALENDAR}/workouts/{workout_a}", headers=h.auth(manager), json={"title": "Expired"}
        ).status_code
        == 403
    )
    assert (
        h.client.delete(f"{CALENDAR}/workouts/{workout_a}", headers=h.auth(manager)).status_code
        == 403
    )
    assert h.client.get(read_a, headers=h.auth(author)).json()["permissions"]["can_manage"]
    assert h.client.post(f"{path_a}/leave", headers=h.auth(author)).status_code == 204
    assert h.client.get(read_a, headers=h.auth(author)).status_code == 404
    assert h.client.get(f"{read_a}/preview", headers=h.auth(author)).status_code == 404

    generation = run_generation_pass(h.sessions, batch_size=1)
    assert (generation.scanned, generation.processed, generation.created, generation.failed) == (
        2,
        2,
        2,
        0,
    )
    with h.sessions() as db:
        generated = db.execute(
            select(ProgramOccurrence, PlannedWorkout)
            .join(PlannedWorkout, PlannedWorkout.occurrence_id == ProgramOccurrence.id)
            .where(ProgramOccurrence.cycle_index == 1)
        ).all()
        assert {o.assignment_id for o, _ in generated} == {id_a, id_b}
        assert {w.created_by_user_id for _, w in generated} == {author.id}
        assert {w.starts_at for _, w in generated} == {clock.at(10, day=3)}
        assert len({w.id for _, w in generated}) == 2
        next_a = next(
            workout.id for occurrence, workout in generated if occurrence.assignment_id == id_a
        )
    assert h.client.get(f"{CALENDAR}/workouts/{next_a}", headers=h.auth(author)).status_code == 404
    assert next_a in {event["id"] for event in _events(h, member, clock)}

    # Expire the entitlement on the real clock used by group routes before archival.
    _expiry(h, manager, datetime.now(UTC) - timedelta(minutes=1))
    permissions = h.client.get(path_a, headers=h.auth(manager)).json()["permissions"]
    assert permissions["can_archive"] and not permissions["can_edit"]
    archived = h.client.post(f"{path_a}/archive", headers=h.auth(manager))
    assert archived.status_code == 200
    assert datetime.fromisoformat(archived.json()["archived_at"]) == expiry
    ended = h.client.get(
        f"{path_a}/program-assignments", headers=h.auth(member), params={"status": "ended"}
    )
    assert [row["id"] for row in ended.json()["items"]] == [id_a]
    member_events = {event["id"]: event for event in _events(h, member, clock)}
    assert {event["program"]["assignment_id"] for event in member_events.values()} == {id_a, id_b}
    assert len(member_events) == 4
    assert workout_a in member_events and next_a not in member_events
    assert not member_events[workout_a]["can_edit"]
    assert run_generation_pass(h.sessions).created == 0
    with h.sessions() as db:
        archived_assignment, other_assignment = (
            db.get(ProgramAssignment, id_a),
            db.get(ProgramAssignment, id_b),
        )
        assert archived_assignment.status == "ended" and archived_assignment.ended_at == expiry
        assert other_assignment.status == "active" and other_assignment.version == 1
        occurrences = db.scalars(select(ProgramOccurrence)).all()
        assert len(occurrences) == 6 and len(db.scalars(select(PlannedWorkout)).all()) == 6
        assert sum(o.state == "retired" and o.assignment_id == id_a for o in occurrences) == 2


def test_group_calendar_membership_uses_effective_half_open_intervals(
    groups_api: GroupTestHarness, group_program_clock: GroupProgramClock
) -> None:
    h, clock = groups_api, group_program_clock
    owner, member = h.new_user(coach=True), h.new_user()
    _expiry(h, owner, clock.at(day=10))
    group = h.create(owner)["public_code"]
    group_path = f"{GROUPS}/{group}"
    pattern = [
        _item("Moved before joining", "12:45"),
        _item("In progress at join", "07:30"),
        _item("Ends at leave", "08:30", duration=30),
        _item("Starts at leave", "09:00", duration=45),
        _item("Overlaps leave", "08:45", duration=45),
        _item("Inside membership gap", "09:45", duration=15),
        _item("Future after leave", "11:00", duration=30),
        _item("Future after removal", "12:30", duration=30),
    ]
    assignment = _assignment(h, owner, _program(h, owner, 1, pattern), group, clock)
    preview_path = f"{ASSIGNMENTS}/{assignment['id']}/preview"
    by_title = {event["title"]: event["id"] for event in _events(h, owner, clock)}
    earlier = by_title["Moved before joining"]
    _move(h, owner, earlier, clock.at(7), clock.at(8), title="Private pre-join note")
    in_progress = by_title["In progress at join"]
    end_boundary, start_boundary = by_title["Ends at leave"], by_title["Starts at leave"]
    overlaps_leave = by_title["Overlaps leave"]
    gap = by_title["Inside membership gap"]
    future, after_removal = by_title["Future after leave"], by_title["Future after removal"]

    def visible_ids() -> set[int]:
        events = _events(h, member, clock)
        ids = {event["id"] for event in events}
        assert len(ids) == len(events)
        assert all(not event["can_edit"] and not event["can_delete"] for event in events)
        return ids

    assert visible_ids() == set()
    clock.now = clock.at(8)
    assert h.join(member, group).status_code == 200
    assert visible_ids() == set(by_title.values()) - {earlier}
    preview = h.client.get(preview_path, headers=h.auth(member))
    assert preview.status_code == 200
    slots = preview.json()["slots"]
    assert {slot["workout_id"] for slot in slots} == visible_ids()
    assert all(slot["title"] != "Private pre-join note" for slot in slots)

    clock.now = clock.at(9)
    assert h.client.post(f"{group_path}/leave", headers=h.auth(member)).status_code == 204
    assert visible_ids() == {in_progress, end_boundary}
    assert h.client.get(preview_path, headers=h.auth(member)).status_code == 404
    clock.now = clock.at(10, 30)
    assert visible_ids() == {in_progress, end_boundary, overlaps_leave}
    assert (
        h.client.get(f"{CALENDAR}/workouts/{start_boundary}", headers=h.auth(member)).status_code
        == 404
    )
    assert h.join(member, group).status_code == 200
    assert visible_ids() == {in_progress, end_boundary, overlaps_leave, future, after_removal}
    assert gap not in visible_ids()

    clock.now = clock.at(11, 30)
    assert (
        h.client.delete(
            f"{group_path}/members/{member.public_code}", headers=h.auth(owner)
        ).status_code
        == 204
    )
    assert visible_ids() == {in_progress, end_boundary, overlaps_leave, future}
    assert (
        h.client.get(f"{CALENDAR}/workouts/{after_removal}", headers=h.auth(member)).status_code
        == 404
    )
    clock.now = clock.at(12)
    assert h.join(member, group).status_code == 200
    assert visible_ids() == {in_progress, end_boundary, overlaps_leave, future, after_removal}
    with h.sessions() as db:
        assert len(db.scalars(select(PlannedWorkout)).all()) == len(pattern)
        original = db.get(PlannedWorkout, earlier)
        assert original.ends_at == clock.at(8)
        assert original.occurrence.nominal_starts_at == clock.at(12, 45)
        assert original.occurrence.time_overridden and original.occurrence.title_overridden
