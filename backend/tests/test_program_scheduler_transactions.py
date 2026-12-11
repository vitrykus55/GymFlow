from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from time import monotonic, sleep
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import select, text

from app import workout_scheduler as worker
from app.models import PlannedWorkout, ProgramAssignment, ProgramOccurrence
from app.services import recurrence
from app.services.program_scheduling import materialize_window as recurrence_materializer

if TYPE_CHECKING:
    from app.models import User
    from tests.group_helpers import GroupTestHarness

pytest_plugins = ("tests.group_helpers",)
pytestmark = pytest.mark.integration
TEMPLATES = "/api/v1/workout-programs"
ASSIGNMENTS = "/api/v1/program-assignments"
CALENDAR = "/api/v1/calendar/workouts"


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    tomorrow = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    current = [tomorrow + timedelta(days=1)]
    monkeypatch.setattr(recurrence, "now_utc", lambda: current[0])
    return current


def _template(api: GroupTestHarness, user: User) -> str:
    response = api.client.post(
        TEMPLATES,
        headers=api.auth(user),
        json={
            "name": "Locking test",
            "cycle_days": 3,
            "items": [
                {"day": day, "title": title, "local_start": "18:00", "duration_minutes": 45}
                for day, title in ((1, "A"), (2, "B"))
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["public_code"]


def _activate(
    api: GroupTestHarness, user: User, clock: list[datetime], group: str | None = None
) -> int:
    response = api.client.post(
        ASSIGNMENTS,
        headers=api.auth(user),
        json={
            "program_code": _template(api, user),
            "anchor_date": str(clock[0].date()),
            "time_zone": "UTC",
            "group_code": group,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _committed(api: GroupTestHarness, assignment_id: int) -> list[tuple]:
    with api.sessions() as db:
        return [
            tuple(row)
            for row in db.execute(
                select(
                    PlannedWorkout.id,
                    ProgramOccurrence.cycle_index,
                    PlannedWorkout.title,
                    PlannedWorkout.starts_at,
                    ProgramOccurrence.state,
                    ProgramOccurrence.time_overridden,
                )
                .join(ProgramOccurrence)
                .where(ProgramOccurrence.assignment_id == assignment_id)
                .order_by(PlannedWorkout.id)
            )
        ]


def _hold_worker(monkeypatch: pytest.MonkeyPatch) -> tuple[Event, Event, list[int]]:
    entered, release = Event(), Event()
    pids: list[int] = []
    real_materialize = worker.materialize_window

    def hold(db, assignment, now, *, allow_late_starts):
        result = real_materialize(db, assignment, now, allow_late_starts=allow_late_starts)
        pids.append(db.scalar(text("select pg_backend_pid()")))
        entered.set()
        assert release.wait(10), "Test failed to release the worker transaction"
        return result

    monkeypatch.setattr(worker, "materialize_window", hold)
    return entered, release, pids


def _assert_blocked_by_worker(api: GroupTestHarness, pid: int) -> None:
    expires = monotonic() + 6
    with api.sessions() as db:
        while monotonic() < expires:
            if db.scalar(
                text(
                    "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                    "WHERE :blocker = ANY(pg_blocking_pids(pid)))"
                ),
                {"blocker": pid},
            ):
                return
            db.rollback()
            sleep(0.02)
    pytest.fail("The concurrent mutation never waited on the worker's PostgreSQL lock.")


def test_overlapping_worker_pass_defers_locked_assignment(
    groups_api: GroupTestHarness, clock: list[datetime], monkeypatch: pytest.MonkeyPatch
) -> None:
    assignment_id = _activate(groups_api, groups_api.new_user(), clock)
    before = _committed(groups_api, assignment_id)
    clock[0] += timedelta(days=1)
    entered, release, _ = _hold_worker(monkeypatch)

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(worker.run_generation_pass, groups_api.sessions, batch_size=1)
        try:
            assert entered.wait(5)
            second = pool.submit(worker.run_generation_pass, groups_api.sessions, batch_size=1)
            assert second.result(timeout=5) == worker.GenerationPass(scanned=1, deferred=1)
            assert _committed(groups_api, assignment_id) == before
        finally:
            release.set()
        assert first.result(timeout=5) == worker.GenerationPass(scanned=1, processed=1, created=1)

    after = _committed(groups_api, assignment_id)
    assert after[:2] == before
    assert len(after) == 3 and after[2][1:3] == (1, "A")
    assert len({row[0] for row in after}) == 3


@pytest.mark.parametrize("command", ["drag", "skip", "shift", "archive"])
def test_worker_serializes_with_calendar_and_assignment_mutations(
    groups_api: GroupTestHarness,
    clock: list[datetime],
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    api = groups_api
    actor = api.new_user(coach=command == "archive")
    group = api.create(actor)["public_code"] if command == "archive" else None
    assignment_id = _activate(api, actor, clock, group)
    before = _committed(api, assignment_id)
    clock[0] += timedelta(days=1)
    entered, release, pids = _hold_worker(monkeypatch)

    next_workout_id = before[1][0]
    effective = clock[0] + timedelta(days=10, hours=12)
    workout_url = f"{CALENDAR}/{next_workout_id}"
    headers = api.auth(actor)
    requests = {
        "drag": (
            "PATCH",
            workout_url,
            {
                "starts_at": effective.isoformat(),
                "ends_at": (effective + timedelta(minutes=45)).isoformat(),
            },
            200,
        ),
        "skip": ("DELETE", workout_url, None, 204),
        "shift": (
            "POST",
            f"{ASSIGNMENTS}/{assignment_id}/shift",
            {"days": 1, "expected_version": 1},
            200,
        ),
        "archive": ("POST", f"/api/v1/groups/{group}/archive", None, 200),
    }
    method, path, body, expected_status = requests[command]
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(worker.run_generation_pass, api.sessions, batch_size=1)
        try:
            assert entered.wait(5)
            mutation = pool.submit(api.client.request, method, path, headers=headers, json=body)
            _assert_blocked_by_worker(api, pids[0])
            assert _committed(api, assignment_id) == before
        finally:
            release.set()
        assert first.result(timeout=5) == worker.GenerationPass(scanned=1, processed=1, created=1)
        response = mutation.result(timeout=5)
        assert response.status_code == expected_status, response.text

    after = _committed(api, assignment_id)
    assert len(after) == len({row[0] for row in after}) == 3
    assert after[0] == before[0]
    assert after[1][0] == next_workout_id
    if command == "drag":
        assert after[1][3:] == (effective, "scheduled", True)
    elif command == "skip":
        assert after[1][4] == "skipped"
        assert api.client.get(workout_url, headers=headers).status_code == 404
    elif command == "shift":
        assert after[1][3] == before[1][3] + timedelta(days=1)
        assert after[2][4] == "hidden"
    else:
        assert [row[4] for row in after] == ["scheduled", "retired", "retired"]
        with api.sessions() as db:
            assert db.get_one(ProgramAssignment, assignment_id).status == "ended"

    monkeypatch.setattr(worker, "materialize_window", recurrence_materializer)
    assert worker.run_generation_pass(api.sessions, batch_size=1).created == 0
    assert _committed(api, assignment_id) == after


def test_worker_rolls_back_both_rows_and_continues_then_retries(
    groups_api: GroupTestHarness, clock: list[datetime], monkeypatch: pytest.MonkeyPatch
) -> None:
    api = groups_api
    actor = api.new_user()
    first = _activate(api, actor, clock)
    second = _activate(api, actor, clock)
    before = _committed(api, first)
    clock[0] += timedelta(days=1)

    def fail_after_flush(db, assignment, now, *, allow_late_starts):
        result = recurrence_materializer(db, assignment, now, allow_late_starts=allow_late_starts)
        if assignment.id == first:
            assert result == 1
            raise RuntimeError("Simulated failure after flushing occurrence and workout")
        return result

    with monkeypatch.context() as changes:
        changes.setattr(worker, "materialize_window", fail_after_flush)
        result = worker.run_generation_pass(api.sessions, batch_size=1)
    assert result == worker.GenerationPass(scanned=2, processed=1, created=1, failed=1)
    with api.sessions() as db:
        assert (
            db.scalars(
                select(ProgramOccurrence.id).where(
                    ProgramOccurrence.assignment_id == first,
                    ProgramOccurrence.cycle_index == 1,
                )
            ).all()
            == []
        )
    assert _committed(api, first) == before
    assert len(_committed(api, second)) == 3

    assert worker.run_generation_pass(api.sessions, batch_size=1) == worker.GenerationPass(
        scanned=2, processed=2, created=1
    )
    assert len(_committed(api, first)) == len(_committed(api, second)) == 3
    with api.sessions() as db:
        assert len(db.scalars(select(ProgramOccurrence.id)).all()) == 6
        assert len(db.scalars(select(PlannedWorkout.id)).all()) == 6


@pytest.mark.parametrize("for_group", [False, True])
def test_concurrent_activation_keeps_one_ongoing_assignment(
    groups_api: GroupTestHarness, clock: list[datetime], for_group: bool
) -> None:
    api = groups_api
    actor = api.new_user(coach=for_group)
    group = api.create(actor)["public_code"] if for_group else None
    headers = api.auth(actor)
    payload = {
        "program_code": _template(api, actor),
        "anchor_date": str(clock[0].date()),
        "time_zone": "UTC",
        "group_code": group,
    }
    start = Barrier(2)

    def activate():
        start.wait(timeout=5)
        return api.client.post(ASSIGNMENTS, headers=headers, json=payload)

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.submit(activate), pool.submit(activate)
        responses = [first.result(timeout=10), second.result(timeout=10)]
    assert sorted(response.status_code for response in responses) == [201, 409]
    assignment = next(response.json() for response in responses if response.status_code == 201)

    with api.sessions() as db:
        assert db.scalars(select(ProgramAssignment.id)).all() == [assignment["id"]]
    records = _committed(api, assignment["id"])
    assert len(records) == len({row[0] for row in records}) == 2

    assignment_path = f"{ASSIGNMENTS}/{assignment['id']}"
    assert (
        api.client.post(
            f"{assignment_path}/pause", headers=headers, json={"expected_version": 1}
        ).status_code
        == 200
    )
    assert api.client.post(ASSIGNMENTS, headers=headers, json=payload).status_code == 409
    assert (
        api.client.post(
            f"{assignment_path}/end", headers=headers, json={"expected_version": 2}
        ).status_code
        == 200
    )
    replacement = api.client.post(ASSIGNMENTS, headers=headers, json=payload)
    assert replacement.status_code == 201, replacement.text
    assert replacement.json()["id"] != assignment["id"]
