from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from secrets import token_hex

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, MetaData, Table, func, inspect, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.core.config import settings
from app.db.session import get_db
from app.main import app
from app.models import PlannedWorkout, User
from app.services import recurrence
from tests.group_helpers import GroupTestHarness
from tests.test_calendar import local_postgres_url as local_postgres_url
from tests.test_coaching_group_migrations import isolated_schema as isolated_schema

pytestmark = pytest.mark.integration
FEATURE_BASE = "20261209_0004"
FEATURE_HEAD = "20261210_0004"
PROGRAM_TABLES = {
    "workout_programs",
    "workout_program_items",
    "program_assignments",
    "program_occurrences",
}
EVENTS = "/api/v1/calendar/events"
WORKOUTS = "/api/v1/calendar/workouts"
LEGACY_START = datetime(2026, 3, 26, 16, tzinfo=UTC)
LEGACY_END = LEGACY_START + timedelta(minutes=45)


def test_fresh_upgrade_installs_workout_program_schema(
    isolated_schema: tuple[Config, Engine],
) -> None:
    config, engine = isolated_schema
    assert inspect(engine).get_table_names() == []

    command.upgrade(config, "head")

    schema = inspect(engine)
    assert PROGRAM_TABLES <= set(schema.get_table_names())
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == FEATURE_HEAD
    occurrence_keys = schema.get_unique_constraints("program_occurrences")
    assert any(
        key["column_names"] == ["assignment_id", "schedule_epoch", "item_key", "cycle_index"]
        for key in occurrence_keys
    )
    workout_links = schema.get_foreign_keys("planned_workouts")
    assert any(
        link["constrained_columns"] == ["occurrence_id"]
        and link["referred_table"] == "program_occurrences"
        and link["options"]["ondelete"] == "CASCADE"
        for link in workout_links
    )
    assert "ix_group_memberships_user_group_joined_at" in {
        index["name"] for index in schema.get_indexes("group_memberships")
    }


def test_populated_upgrade_and_downgrade_preserve_manual_workout_without_exposing_group_event(
    isolated_schema: tuple[Config, Engine], monkeypatch: pytest.MonkeyPatch
) -> None:
    config, engine = isolated_schema
    command.upgrade(config, FEATURE_BASE)
    legacy_workouts = Table("planned_workouts", MetaData(), autoload_with=engine)
    assert "occurrence_id" not in legacy_workouts.c

    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db() -> Iterator[Session]:
        with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(token_hex(32)))
    now = datetime.now(UTC) + timedelta(minutes=5)
    monkeypatch.setattr(recurrence, "now_utc", lambda: now)

    with TestClient(app) as client:
        harness = GroupTestHarness(client, sessions, token_hex(12))
        creator = harness.new_user(coach=True)
        outsider = harness.new_user()
        with engine.begin() as connection:
            legacy = (
                connection.execute(
                    legacy_workouts.insert()
                    .values(
                        created_by_user_id=creator.id,
                        title="Existing manual workout",
                        starts_at=LEGACY_START,
                        ends_at=LEGACY_END,
                    )
                    .returning(*legacy_workouts.c)
                )
                .mappings()
                .one()
            )

        command.upgrade(config, "head")
        original_event = _legacy_event(client, harness, creator, outsider, legacy["id"])
        group = harness.create(creator)
        authorization = harness.auth(creator)
        generated_start = now.replace(microsecond=0) + timedelta(hours=1)
        program = client.post(
            "/api/v1/workout-programs",
            headers=authorization,
            json={
                "name": "Group program migration fixture",
                "cycle_days": 2,
                "items": [
                    {
                        "day": 1,
                        "local_start": generated_start.time().isoformat(),
                        "duration_minutes": 30,
                        "title": "Generated group workout",
                    }
                ],
            },
        )
        assert program.status_code == 201
        assignment = client.post(
            "/api/v1/program-assignments",
            headers=authorization,
            json={
                "program_code": program.json()["public_code"],
                "group_code": group["public_code"],
                "anchor_date": generated_start.date().isoformat(),
                "time_zone": "UTC",
            },
        )
        assert assignment.status_code == 201

        with sessions() as db:
            generated = db.scalars(
                select(PlannedWorkout).where(PlannedWorkout.occurrence_id.is_not(None))
            ).one()
            generated_id = generated.id
            assert generated.created_by_user_id == creator.id
        assert generated_id != legacy["id"]
        visible = client.get(f"{WORKOUTS}/{generated_id}", headers=authorization)
        assert visible.status_code == 200
        assert visible.json()["program"]["group_code"] == group["public_code"]
        assert visible.json()["program"]["assignment_id"] == assignment.json()["id"]

    command.downgrade(config, FEATURE_BASE)
    assert PROGRAM_TABLES.isdisjoint(inspect(engine).get_table_names())
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == FEATURE_BASE
        assert connection.execute(select(legacy_workouts)).mappings().all() == [legacy]

    command.upgrade(config, "head")
    with sessions() as db:
        assert db.get(PlannedWorkout, generated_id) is None
        assert db.scalar(select(func.count()).select_from(PlannedWorkout)) == 1
    with TestClient(app) as client:
        assert _legacy_event(client, harness, creator, outsider, legacy["id"]) == original_event
        assert client.get(f"{WORKOUTS}/{generated_id}", headers=authorization).status_code == 404


def _legacy_event(
    client: TestClient, harness: GroupTestHarness, creator: User, outsider: User, workout_id: int
) -> dict:
    range_ = {"from": LEGACY_START.isoformat(), "to": LEGACY_END.isoformat()}
    owner_response = client.get(EVENTS, headers=harness.auth(creator), params=range_)
    assert owner_response.status_code == 200
    (event,) = owner_response.json()
    assert event["id"] == workout_id
    assert event["created_by_user_id"] == creator.id
    assert event["can_edit"] and event["can_delete"]
    assert "program" not in event

    outsider_auth = harness.auth(outsider)
    outsider_response = client.get(EVENTS, headers=outsider_auth, params=range_)
    assert outsider_response.status_code == 200 and outsider_response.json() == []
    workout_path = f"{WORKOUTS}/{workout_id}"
    denied = client.patch(workout_path, headers=outsider_auth, json={"title": "Rejected"})
    assert denied.status_code == 404
    assert client.delete(workout_path, headers=outsider_auth).status_code == 404
    return event
