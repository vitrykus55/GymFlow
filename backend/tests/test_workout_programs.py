from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import select

from app.models.planned_workout import PlannedWorkout
from app.models.program_occurrence import ProgramOccurrence
from app.models.user import User
from app.services import recurrence
from app.workout_scheduler import run_generation_pass

if TYPE_CHECKING:
    from httpx import Response

    from tests.group_helpers import GroupTestHarness

pytest_plugins = ("tests.group_helpers",)
pytestmark = pytest.mark.integration
PROGRAMS = "/api/v1/workout-programs"
ASSIGNMENTS = "/api/v1/program-assignments"
EVENTS = "/api/v1/calendar/events"
WORKOUTS = "/api/v1/calendar/workouts"


def _instant(value: str) -> datetime:
    return datetime.fromisoformat(value)


@dataclass
class Clock:
    now: datetime

    def set(self, stamp: str) -> None:
        self.now = _instant(stamp).astimezone(UTC)


@dataclass
class PersonalProgram:
    harness: GroupTestHarness
    user: User

    def call(self, method: str, path: str, **kwargs) -> Response:
        return self.harness.client.request(
            method, path, headers=self.harness.auth(self.user), **kwargs
        )

    def create(self, days: int, items: list[dict]) -> dict:
        response = self.call(
            "POST", PROGRAMS, json={"name": "Strength plan", "cycle_days": days, "items": items}
        )
        assert response.status_code == 201, response.json()
        return response.json()

    def activate(self, template: dict, anchor: str) -> dict:
        response = self.call("POST", ASSIGNMENTS, json=self.activation_data(template, anchor))
        assert response.status_code == 201, response.json()
        return response.json()

    def activation_data(self, template: dict, anchor: str) -> dict:
        return {
            "program_code": template["public_code"],
            "anchor_date": anchor,
            "time_zone": "Europe/Warsaw",
        }

    def preview(self, assignment: dict, cycles: int = 1) -> dict:
        response = self.call(
            "GET", f"{ASSIGNMENTS}/{assignment['id']}/preview", params={"cycles": cycles}
        )
        assert response.status_code == 200, response.json()
        return response.json()

    def events(self, start: str = "2026-12-01", end: str = "2027-01-01") -> list[dict]:
        response = self.call(
            "GET",
            EVENTS,
            params={"from": f"{start}T00:00:00Z", "to": f"{end}T00:00:00Z"},
        )
        assert response.status_code == 200, response.json()
        return response.json()

    def edit_workout(self, workout_id: int, **changes) -> dict:
        response = self.call("PATCH", f"{WORKOUTS}/{workout_id}", json=changes)
        assert response.status_code == 200, response.json()
        return response.json()

    def skip(self, workout_id: int) -> None:
        response = self.call("DELETE", f"{WORKOUTS}/{workout_id}")
        assert response.status_code == 204 and response.content == b""

    def command(self, assignment: dict, command: str, **changes) -> dict:
        response = self.call(
            "POST",
            f"{ASSIGNMENTS}/{assignment['id']}/{command}",
            json={"expected_version": assignment["version"], **changes},
        )
        assert response.status_code == 200, response.json()
        return response.json()

    def edit_schedule(self, assignment: dict, days: int, items: list[dict]) -> dict:
        response = self.call(
            "PUT",
            f"{ASSIGNMENTS}/{assignment['id']}",
            json={
                "expected_version": assignment["version"],
                "name": assignment["name"],
                "cycle_days": days,
                "items": items,
            },
        )
        assert response.status_code == 200, response.json()
        return response.json()

    def run_worker(self) -> int:
        result = run_generation_pass(self.harness.sessions, batch_size=1)
        assert result.failed == result.deferred == 0
        return result.created

    def rows(self, assignment: dict) -> list[tuple[PlannedWorkout, ProgramOccurrence]]:
        with self.harness.sessions() as db:
            rows = db.execute(
                select(PlannedWorkout, ProgramOccurrence)
                .join(PlannedWorkout.occurrence)
                .where(ProgramOccurrence.assignment_id == assignment["id"])
                .order_by(PlannedWorkout.id)
            )
            return [(workout, occurrence) for workout, occurrence in rows]


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock(_instant("2026-12-10T07:00:00Z"))
    monkeypatch.setattr(recurrence, "now_utc", lambda: clock.now)
    return clock


@pytest.fixture
def personal(groups_api: GroupTestHarness) -> PersonalProgram:
    return PersonalProgram(groups_api, groups_api.new_user())


def _item(title: str, day: int, start: str, duration: int = 60, notes: str | None = None) -> dict:
    return {
        "title": title,
        "day": day,
        "local_start": start,
        "duration_minutes": duration,
        "description": notes,
    }


def _assert_workout(
    event: dict,
    workout: PlannedWorkout,
    occurrence: ProgramOccurrence,
    item: dict,
    starts: datetime,
    owner_id: int,
    cycle_index: int,
) -> None:
    ends = starts + timedelta(minutes=item["duration_minutes"])
    assert type(event["id"]) is int and event["id"] == workout.id
    assert event["created_by_user_id"] == workout.created_by_user_id == owner_id
    assert event["title"] == workout.title == item["title"]
    assert event["description"] == workout.description == item["description"]
    assert event["starts_at"].endswith("Z") and event["ends_at"].endswith("Z")
    assert _instant(event["starts_at"]) == workout.starts_at == starts
    assert _instant(event["ends_at"]) == workout.ends_at == ends
    assert occurrence.nominal_starts_at == starts and occurrence.nominal_ends_at == ends
    assert event["program"]["cycle_index"] == occurrence.cycle_index == cycle_index
    assert event["can_edit"] and event["can_delete"] and event["kind"] == "planned_workout"


@pytest.mark.parametrize(
    ("days", "items", "expected_starts", "horizon_end"),
    [
        (
            7,
            [
                _item("Leg day", 1, "18:00", 75, "Squats and split squats"),
                _item("Chest day", 2, "17:30", 50, "Bench press and push-ups"),
                _item("Arm day", 5, "19:15", 40, "Curls and triceps extensions"),
            ],
            ["2026-12-14T17:00:00Z", "2026-12-15T16:30:00Z", "2026-12-18T18:15:00Z"],
            "2026-12-21",
        ),
        (
            6,
            [
                _item("Workout A", 1, "07:30", 45, "Pull-ups and rows"),
                _item("Workout B", 3, "21:45", 85, "Overhead press and dips"),
            ],
            ["2026-12-14T06:30:00Z", "2026-12-16T20:45:00Z"],
            "2026-12-20",
        ),
    ],
    ids=["weekly-monday-tuesday-friday", "six-day-with-three-trailing-rest-days"],
)
def test_activation_persists_exactly_one_cycle_and_refills_each_repetition(
    personal: PersonalProgram,
    clock: Clock,
    days: int,
    items: list[dict],
    expected_starts: list[str],
    horizon_end: str,
) -> None:
    clock.set("2026-12-14T05:00:00Z")
    anchor = "2026-12-14"
    template = personal.create(days, items)
    assignment = personal.activate(template, anchor)
    assert assignment["target"] == {"kind": "personal", "user_id": personal.user.id}
    assert assignment["items"] == template["items"]
    with personal.harness.sessions() as db:
        assert db.get_one(User, personal.user.id).memberships == []
    preview = personal.preview(assignment)
    assert preview["horizon_start"] == anchor
    assert preview["horizon_end_exclusive"] == horizon_end
    events = personal.events()
    rows = personal.rows(assignment)
    assert len(rows) == len(events) == len(preview["slots"]) == len(items)
    first_ids = [event["id"] for event in events]
    assert len(set(first_ids)) == len(items)
    for (workout, occurrence), event, item, start in zip(
        rows, events, items, expected_starts, strict=True
    ):
        _assert_workout(event, workout, occurrence, item, _instant(start), personal.user.id, 0)
    assert personal.run_worker() == 0

    for index, (item, start) in enumerate(zip(items, expected_starts, strict=True)):
        next_start = _instant(start) + timedelta(days=days)
        local_entry_day = _instant(anchor) + timedelta(days=item["day"])
        clock.set(f"{local_entry_day.date()}T05:00:00Z")
        upcoming = personal.preview(assignment)["slots"]
        projection = next(
            slot for slot in upcoming if slot["cycle_index"] == 1 and slot["title"] == item["title"]
        )
        assert projection["status"] == "projected"
        assert projection["nominal_starts_at"] == next_start.isoformat().replace("+00:00", "Z")
        assert len(personal.events()) == len(items) + index
        assert personal.run_worker() == 1 and personal.run_worker() == 0
        events = personal.events()
        next_event = next(
            event
            for event in events
            if event["title"] == item["title"] and event["program"]["cycle_index"] == 1
        )
        new_rows = personal.rows(assignment)
        assert len(new_rows) == len(events) == len(items) + index + 1
        workout, occurrence = new_rows[-1]
        assert next_event["id"] not in first_ids
        _assert_workout(next_event, workout, occurrence, item, next_start, personal.user.id, 1)


def test_one_day_window_ignores_past_starts_and_allows_overnight_workout(
    personal: PersonalProgram, clock: Clock
) -> None:
    items = [_item("Early", 1, "06:00"), _item("Overnight", 1, "23:30", 120)]
    template = personal.create(1, items)
    assignment = personal.activate(template, "2026-12-10")
    preview = personal.preview(assignment)
    assert preview["horizon_end_exclusive"] == "2026-12-11"
    assert [slot["title"] for slot in preview["slots"]] == ["Overnight"]
    (event,) = personal.events()
    assert event["starts_at"] == "2026-12-10T22:30:00Z"
    assert event["ends_at"] == "2026-12-11T00:30:00Z"
    assert personal.events("2026-12-11", "2026-12-12") == [event]
    assert personal.rows(assignment)[0][0].title == "Overnight"
    assert personal.run_worker() == 0
    clock.set("2026-12-11T07:00:00Z")
    assert personal.run_worker() == 1
    assert [row[0].title for row in personal.rows(assignment)] == ["Overnight", "Overnight"]


def test_worker_materializes_midnight_workout_between_passes(
    personal: PersonalProgram, clock: Clock
) -> None:
    item = _item("Midnight session", 1, "00:00")
    template = personal.create(1, [item])
    assignment = personal.activate(template, "2026-12-11")

    clock.set("2026-12-10T23:59:40+01:00")
    assert personal.run_worker() == 0
    assert personal.rows(assignment) == personal.events() == []

    clock.set("2026-12-11T00:00:10+01:00")
    assert personal.run_worker() == 1
    ((workout, occurrence),) = personal.rows(assignment)
    (event,) = personal.events()
    _assert_workout(
        event,
        workout,
        occurrence,
        item,
        _instant("2026-12-11T00:00:00+01:00"),
        personal.user.id,
        0,
    )

    assert personal.run_worker() == 0
    assert [(row.id, slot.id) for row, slot in personal.rows(assignment)] == [
        (workout.id, occurrence.id)
    ]
    assert personal.events() == [event]


@pytest.mark.parametrize(
    ("seconds", "expected_titles"),
    [(0, ["Midnight session", "Evening session"]), (1, ["Evening session"])],
    ids=["at-grace-limit", "past-grace-limit"],
)
def test_worker_limits_late_starts_to_two_minutes(
    personal: PersonalProgram, clock: Clock, seconds: int, expected_titles: list[str]
) -> None:
    template = personal.create(
        1, [_item("Midnight session", 1, "00:00"), _item("Evening session", 1, "18:00")]
    )
    assignment = personal.activate(template, "2026-12-11")
    assert personal.rows(assignment) == []

    clock.set(f"2026-12-11T00:02:{seconds:02d}+01:00")
    assert personal.run_worker() == len(expected_titles)
    assert [workout.title for workout, _ in personal.rows(assignment)] == expected_titles


@pytest.mark.parametrize("command", ["activate", "resume"])
def test_worker_respects_lifecycle_cutoff_after_midnight_start(
    personal: PersonalProgram, clock: Clock, command: str
) -> None:
    template = personal.create(1, [_item("Midnight session", 1, "00:00")])
    anchor = "2026-12-11"
    if command == "resume":
        assignment = personal.activate(template, anchor)
        assignment = personal.command(assignment, "pause")

    clock.set("2026-12-10T23:59:40+01:00")
    assert personal.run_worker() == 0

    clock.set("2026-12-11T00:00:10+01:00")
    if command == "resume":
        assignment = personal.command(assignment, "resume")
    else:
        assignment = personal.activate(template, anchor)

    assert personal.run_worker() == 0
    assert personal.rows(assignment) == personal.events() == []


def test_worker_respects_recent_backwards_shift_after_midnight_start(
    personal: PersonalProgram, clock: Clock
) -> None:
    template = personal.create(1, [_item("Midnight session", 1, "00:00")])
    assignment = personal.activate(template, "2026-12-12")

    clock.set("2026-12-11T00:00:10+01:00")
    shifted = personal.command(assignment, "shift", days=-1)
    assert shifted["anchor_date"] == "2026-12-11"
    assert personal.rows(shifted) == []

    clock.set("2026-12-11T00:00:11+01:00")
    assert personal.run_worker() == 0
    assert personal.rows(shifted) == personal.events() == []

    clock.set("2026-12-12T00:00:10+01:00")
    assert personal.run_worker() == 1
    ((workout, occurrence),) = personal.rows(shifted)
    assert occurrence.cycle_index == 1
    assert workout.starts_at == _instant("2026-12-12T00:00:00+01:00")


def test_three_day_window_queues_a_future_anchor_until_its_date_enters(
    personal: PersonalProgram, clock: Clock
) -> None:
    template = personal.create(3, [_item("Morning", 1, "10:00"), _item("Evening", 1, "19:00")])
    assignment = personal.activate(template, "2026-12-13")
    preview = personal.preview(assignment)
    assert preview["horizon_start"] == "2026-12-10"
    assert preview["horizon_end_exclusive"] == preview["preview_start"] == "2026-12-13"
    assert len(preview["slots"]) == 2 and {slot["status"] for slot in preview["slots"]} == {
        "projected"
    }
    assert personal.events() == personal.rows(assignment) == []
    assert personal.run_worker() == 0
    clock.set("2026-12-11T07:00:00Z")
    assert personal.events() == []
    assert personal.run_worker() == 2
    events = personal.events()
    assert [event["starts_at"] for event in events] == [
        "2026-12-13T09:00:00Z",
        "2026-12-13T18:00:00Z",
    ]
    assert len({event["id"] for event in events}) == 2


@pytest.mark.parametrize(
    ("anchor", "expected_start", "expected_end"),
    [
        ("2026-03-29", "2026-03-29T01:30:00Z", "2026-03-29T03:30:00Z"),
        ("2026-10-25", "2026-10-25T00:30:00Z", "2026-10-25T02:30:00Z"),
    ],
    ids=["warsaw-spring-gap", "warsaw-autumn-fold"],
)
def test_warsaw_dst_preview_matches_persisted_elapsed_workout(
    personal: PersonalProgram, clock: Clock, anchor: str, expected_start: str, expected_end: str
) -> None:
    clock.set(f"{anchor}T00:00:00Z")
    item = _item("DST session", 1, "02:30", 120, "Same local time every cycle")
    template = personal.create(1, [item])
    response = personal.call(
        "POST",
        f"{PROGRAMS}/{template['public_code']}/preview",
        json={"anchor_date": anchor, "time_zone": "Europe/Warsaw"},
    )
    assert response.status_code == 200, response.json()
    (projected,) = response.json()["slots"]
    assert projected["nominal_starts_at"] == expected_start
    assert projected["nominal_ends_at"] == expected_end
    assignment = personal.activate(template, anchor)
    end = (_instant(anchor) + timedelta(days=1)).date().isoformat()
    (event,) = personal.events(anchor, end)
    workout, occurrence = personal.rows(assignment)[0]
    _assert_workout(event, workout, occurrence, item, _instant(expected_start), personal.user.id, 0)
    (scheduled,) = personal.preview(assignment)["slots"]
    assert scheduled["nominal_starts_at"] == scheduled["effective_starts_at"] == expected_start
    assert scheduled["nominal_ends_at"] == scheduled["effective_ends_at"] == expected_end
    assert scheduled["workout_id"] == event["id"]


def test_drag_beyond_horizon_keeps_the_same_id_and_allows_a_future_overlap(
    personal: PersonalProgram, clock: Clock
) -> None:
    template = personal.create(3, [_item("Repeat", 1, "18:00")])
    assignment = personal.activate(template, "2026-12-10")
    (first,) = personal.events()
    moved = personal.edit_workout(
        first["id"], starts_at="2026-12-16T18:00:00+01:00", ends_at="2026-12-16T19:00:00+01:00"
    )
    assert moved["id"] == first["id"]
    assert moved["program"]["overrides"] == {"time": True, "title": False, "description": False}
    assert personal.events("2026-12-10", "2026-12-13") == []
    assert personal.run_worker() == personal.run_worker() == 0

    clock.set("2026-12-11T07:00:00Z")
    assert personal.run_worker() == 1
    clock.set("2026-12-13T07:00:00Z")
    assert personal.run_worker() == 0
    clock.set("2026-12-14T07:00:00Z")
    assert personal.run_worker() == 1 and personal.run_worker() == 0
    events = personal.events("2026-12-16", "2026-12-17")
    assert len(events) == 2
    assert events[0]["id"] == first["id"] != events[1]["id"]
    assert [event["program"]["cycle_index"] for event in events] == [0, 2]
    assert events[0]["starts_at"] == events[1]["starts_at"] == moved["starts_at"]

    clock.set("2026-12-17T07:00:00Z")
    assert personal.run_worker() == 1
    rows = personal.rows(assignment)
    assert [occurrence.cycle_index for _, occurrence in rows] == [0, 1, 2, 3]
    assert rows[0][0].id == first["id"]
    assert rows[0][0].starts_at == _instant(moved["starts_at"])
    assert rows[0][1].nominal_date.isoformat() == "2026-12-10"


def test_shift_preserves_overrides_skips_effective_history_and_rejects_replay(
    personal: PersonalProgram, clock: Clock
) -> None:
    items = [
        _item("Effective future", 1, "09:00"),
        _item("Ordinary", 1, "18:00"),
        _item("Moved", 1, "20:00"),
        _item("Content", 2, "18:00", notes="Original notes"),
        _item("Skip", 2, "19:00"),
        _item("Effective history", 3, "18:00"),
    ]
    template = personal.create(3, items)
    assignment = personal.activate(template, "2026-12-10")
    originals = {event["title"]: event for event in personal.events()}
    ordinary_id = originals["Ordinary"]["id"]
    moved_id = originals["Moved"]["id"]
    future_id = originals["Effective future"]["id"]
    history_id = originals["Effective history"]["id"]
    content_id = originals["Content"]["id"]
    skip_id = originals["Skip"]["id"]
    moved = personal.edit_workout(
        moved_id, starts_at="2026-12-15T17:00:00Z", ends_at="2026-12-15T18:00:00Z"
    )
    effective_future = personal.edit_workout(
        future_id, starts_at="2026-12-14T08:00:00Z", ends_at="2026-12-14T09:00:00Z"
    )
    effective_history = personal.edit_workout(
        history_id, starts_at="2026-12-10T08:00:00Z", ends_at="2026-12-10T09:00:00Z"
    )
    old_content = originals["Content"]
    content = personal.edit_workout(
        content_id,
        title="Edited content",
        description=old_content["description"],
        starts_at=old_content["starts_at"],
        ends_at=old_content["ends_at"],
    )
    assert content["program"]["overrides"] == {"time": False, "title": True, "description": False}
    personal.skip(skip_id)
    assert personal.run_worker() == personal.run_worker() == 0

    clock.set("2026-12-10T10:00:00Z")
    assert _instant(effective_history["starts_at"]) < clock.now
    assert _instant(effective_history["program"]["nominal_starts_at"]) > clock.now
    assert _instant(effective_future["starts_at"]) > clock.now
    assert _instant(effective_future["program"]["nominal_starts_at"]) < clock.now
    shifted = personal.command(assignment, "shift", days=1)
    assert shifted["anchor_date"] == "2026-12-11"
    assert shifted["version"] == assignment["version"] + 1
    shifted_events = {event["id"]: event for event in personal.events()}
    assert set(shifted_events) == {ordinary_id, moved_id, future_id, history_id, content_id}
    assert shifted_events[ordinary_id]["starts_at"] == "2026-12-11T17:00:00Z"
    assert shifted_events[moved_id]["starts_at"] == moved["starts_at"]
    assert shifted_events[moved_id]["program"]["nominal_date"] == "2026-12-11"
    assert shifted_events[future_id]["starts_at"] == effective_future["starts_at"]
    assert shifted_events[future_id]["program"]["nominal_date"] == "2026-12-11"
    assert shifted_events[history_id]["starts_at"] == effective_history["starts_at"]
    assert shifted_events[history_id]["program"] == effective_history["program"]
    assert shifted_events[content_id]["starts_at"] == "2026-12-12T17:00:00Z"
    assert shifted_events[content_id]["title"] == "Edited content"
    assert shifted_events[content_id]["description"] == "Original notes"
    skipped = next(slot for slot in personal.preview(shifted)["slots"] if slot["title"] == "Skip")
    assert skipped["status"] == "skipped"
    assert skipped["nominal_date"] == "2026-12-12" and skipped["effective_starts_at"] is None
    assert personal.call("GET", f"{WORKOUTS}/{skip_id}").status_code == 404

    replay = personal.call(
        "POST",
        f"{ASSIGNMENTS}/{assignment['id']}/shift",
        json={"days": 1, "expected_version": assignment["version"]},
    )
    assert replay.status_code == 409
    assert replay.json() == {
        "detail": f"Version conflict. Current version is {shifted['version']}."
    }
    assert personal.run_worker() == 0
    assert {event["id"]: event for event in personal.events()} == shifted_events

    earlier = personal.command(shifted, "shift", days=-2)
    assert earlier["anchor_date"] == "2026-12-09"
    earlier_events = {event["id"]: event for event in personal.events()}
    assert ordinary_id not in earlier_events and skip_id not in earlier_events
    assert earlier_events[history_id]["starts_at"] == effective_history["starts_at"]
    assert earlier_events[content_id]["starts_at"] == "2026-12-10T17:00:00Z"
    assert earlier_events[content_id]["title"] == "Edited content"
    # A legitimate later repetition must still appear even when the previous one was skipped.
    clock.set("2026-12-11T10:00:00Z")
    personal.run_worker()
    assert personal.run_worker() == 0
    (skip_repetition,) = [event for event in personal.events() if event["title"] == "Skip"]
    assert skip_repetition["id"] != skip_id
    assert skip_repetition["program"]["cycle_index"] == 1
    assert skip_repetition["starts_at"] == "2026-12-13T18:00:00Z"
    workout, occurrence = next(row for row in personal.rows(assignment) if row[0].id == skip_id)
    assert workout.id == skip_id and occurrence.state == "skipped"
    assert occurrence.nominal_date.isoformat() == "2026-12-10"


def test_pause_resume_edit_cycle_length_and_end_reconcile_without_resurrection(
    personal: PersonalProgram, clock: Clock
) -> None:
    items = [
        _item("History", 1, "09:00"),
        _item("Move later", 2, "17:00", notes="Original notes"),
        _item("Elapsed during pause", 2, "19:00"),
        _item("Remove with future exception", 3, "20:00"),
    ]
    template = personal.create(3, items)
    assignment = personal.activate(template, "2026-12-10")
    originals = {event["title"]: event for event in personal.events()}
    history_id = originals["History"]["id"]
    moved_id = originals["Move later"]["id"]
    expired_id = originals["Elapsed during pause"]["id"]
    removed_id = originals["Remove with future exception"]["id"]
    personal.edit_workout(
        moved_id,
        title="Personal title",
        starts_at="2026-12-18T18:00:00Z",
        ends_at="2026-12-18T19:00:00Z",
    )
    personal.edit_workout(
        removed_id,
        starts_at="2026-12-19T18:00:00Z",
        ends_at="2026-12-19T19:00:00Z",
    )
    clock.set("2026-12-10T12:00:00Z")
    paused = personal.command(assignment, "pause")
    assert paused["status"] == "paused" and paused["paused_at"] == "2026-12-10T12:00:00Z"
    assert [event["id"] for event in personal.events()] == [history_id]

    clock.set("2026-12-12T12:00:00Z")
    assert personal.run_worker() == 0
    resumed = personal.command(paused, "resume")
    assert resumed["status"] == "active" and resumed["paused_at"] is None
    assert resumed["anchor_date"] == assignment["anchor_date"]
    events = {event["id"]: event for event in personal.events()}
    assert events[moved_id]["starts_at"] == "2026-12-18T18:00:00Z"
    assert events[removed_id]["starts_at"] == "2026-12-19T18:00:00Z"
    assert expired_id not in events
    states = {workout.id: occurrence.state for workout, occurrence in personal.rows(assignment)}
    assert states[expired_id] == "retired"

    history, moved, expired, _removed = resumed["items"]
    edited = personal.edit_schedule(
        resumed,
        3,
        [expired, {**moved, "title": "New cadence title", "description": "Revised"}, history],
    )
    assert [item["item_key"] for item in edited["items"]] == [
        expired["item_key"],
        moved["item_key"],
        history["item_key"],
    ]
    edited_events = {event["id"]: event for event in personal.events()}
    assert edited_events[moved_id]["title"] == "Personal title"
    assert edited_events[moved_id]["description"] == "Revised"
    assert edited_events[moved_id]["starts_at"] == "2026-12-18T18:00:00Z"
    assert removed_id not in edited_events
    assert edited_events[history_id]["starts_at"] == originals["History"]["starts_at"]
    (initial_repeat,) = [
        event
        for event in edited_events.values()
        if event["title"] == "History" and event["program"]["cycle_index"] == 1
    ]
    personal.skip(initial_repeat["id"])

    longer = personal.edit_schedule(edited, 4, edited["items"])
    current_events = {event["id"]: event for event in personal.events()}
    assert moved_id not in current_events and removed_id not in current_events
    assert initial_repeat["id"] not in current_events
    (new_repeat,) = [
        event
        for event in current_events.values()
        if event["title"] == "History" and event["program"]["cycle_index"] == 1
    ]
    assert new_repeat["starts_at"] == "2026-12-14T08:00:00Z"
    assert new_repeat["program"]["schedule_epoch"] == 2
    assert new_repeat["id"] != initial_repeat["id"]
    states = {workout.id: occurrence.state for workout, occurrence in personal.rows(assignment)}
    assert states[moved_id] == states[removed_id] == states[initial_repeat["id"]] == "retired"

    ended = personal.command(longer, "end")
    assert ended["status"] == "ended" and ended["ended_at"] == "2026-12-12T12:00:00Z"
    assert not ended["permissions"]["can_manage"]
    clock.set("2026-12-22T12:00:00Z")
    assert personal.run_worker() == 0
    (historical,) = personal.events()
    assert historical["id"] == history_id
    assert historical["starts_at"] == originals["History"]["starts_at"]
    assert not historical["can_edit"] and not historical["can_delete"]
    terminal = personal.call(
        "POST",
        f"{ASSIGNMENTS}/{ended['id']}/resume",
        json={"expected_version": ended["version"]},
    )
    assert terminal.status_code == 409


def test_private_template_archive_and_ongoing_assignment_version_rules(
    personal: PersonalProgram, clock: Clock
) -> None:
    template = personal.create(3, [_item("Strength", 1, "18:00")])
    path = f"{PROGRAMS}/{template['public_code']}"
    stranger = PersonalProgram(personal.harness, personal.harness.new_user())
    assert stranger.call("GET", path).status_code == 404
    assert stranger.call("GET", PROGRAMS).json()["items"] == []
    assert (
        stranger.call(
            "POST", ASSIGNMENTS, json=stranger.activation_data(template, "2026-12-10")
        ).status_code
        == 404
    )
    assignment = personal.activate(template, "2026-12-10")
    assert stranger.call("GET", f"{ASSIGNMENTS}/{assignment['id']}").status_code == 404
    activation = personal.activation_data(template, "2026-12-10")
    assert personal.call("POST", ASSIGNMENTS, json=activation).status_code == 409
    paused = personal.command(assignment, "pause")
    assert personal.call("POST", ASSIGNMENTS, json=activation).status_code == 409
    personal.command(paused, "end")
    replacement = personal.activate(template, "2026-12-10")
    assert replacement["id"] != assignment["id"]

    (item,) = template["items"]
    edit = personal.call(
        "PUT",
        path,
        json={
            "expected_version": template["version"],
            "name": template["name"],
            "cycle_days": template["cycle_days"],
            "items": [{**item, "title": "New title"}],
        },
    )
    assert edit.status_code == 200 and edit.json()["items"][0]["item_key"] == item["item_key"]
    archive = personal.call(
        "POST", f"{path}/archive", json={"expected_version": edit.json()["version"]}
    )
    assert archive.status_code == 200 and archive.json()["archived_at"] is not None
    assert personal.call("GET", PROGRAMS).json()["items"] == [archive.json()]
    clock.set("2026-12-11T08:00:00Z")
    assert personal.run_worker() == 1
    assert {event["title"] for event in personal.events()} == {"Strength"}
    personal.command(replacement, "end")
    assert personal.call("POST", ASSIGNMENTS, json=activation).status_code == 409
