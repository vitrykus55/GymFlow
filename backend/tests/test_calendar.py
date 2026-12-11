import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import SecretStr
from sqlalchemy import MetaData, Table, create_engine, delete, inspect, select, update
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema, DropSchema

from alembic import command
from app.core import security
from app.core.config import settings
from app.db.session import get_db
from app.main import app
from app.models import Booking, ClassSession, ClassType, PlannedWorkout, User
from app.models.enums import UserRole
from tests.test_postgresql_integration import _is_same_database

WORKOUTS = "/api/v1/calendar/workouts"
EVENTS = "/api/v1/calendar/events"
WORKOUT = {
    "title": "  Front lever  ",
    "description": "False grip <progression>\n3 sets",
    "starts_at": "2026-03-26T17:00:00+01:00",
    "ends_at": "2026-03-26T17:45:00+01:00",
}
WEEK = {"from": "2026-03-23T00:00:00+01:00", "to": "2026-03-30T00:00:00+02:00"}


@pytest.fixture(autouse=True)
def jwt_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        security.settings,
        "jwt_secret_key",
        SecretStr("test-jwt-secret-key-that-is-at-least-32-characters-long"),
    )


def _authorization(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {security.create_access_token(user_id)}"}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    db = Mock(spec=Session)
    db.get.return_value = User(id=1, role=UserRole.CLIENT, is_active=True)
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    with TestClient(app) as test_client:
        yield test_client
    # These requests should fail before reaching any calendar query or mutation.
    db.add.assert_not_called()
    db.scalar.assert_not_called()
    db.scalars.assert_not_called()
    db.execute.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    ("method", "path", "request_options"),
    [
        ("POST", WORKOUTS, {"json": WORKOUT}),
        ("PATCH", f"{WORKOUTS}/1", {"json": {"title": "Updated"}}),
        ("DELETE", f"{WORKOUTS}/1", {}),
        ("GET", EVENTS, {"params": WEEK}),
    ],
)
def test_calendar_requires_bearer_authentication(
    client: TestClient, method: str, path: str, request_options: dict[str, object]
) -> None:
    response = client.request(method, path, **request_options)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "changes",
    [
        {"title": " \t\n "},
        {"title": "x" * 121},
        {"description": "x" * 5001},
        {"starts_at": "2026-03-26T17:00:00"},
        {"starts_at": 1774540800},
        {"starts_at": "1774540800"},
        {"ends_at": "2026-03-26T16:00:00Z"},
        {"ends_at": "2026-03-26T15:59:59Z"},
        {"created_by_user_id": 2},
        {"group_id": 2},
        {"can_edit": True},
        {"can_delete": True},
    ],
)
def test_create_rejects_invalid_or_protected_fields(
    client: TestClient, changes: dict[str, object]
) -> None:
    response = client.post(WORKOUTS, headers=_authorization(1), json=WORKOUT | changes)

    assert response.status_code == 422
    assert response.json()["detail"]


@pytest.mark.parametrize(
    "changes",
    [
        {"title": None},
        {"starts_at": None},
        {"ends_at": None},
        {"starts_at": "2026-03-26T17:00:00"},
        {"created_by_user_id": 2},
        {"can_edit": True},
    ],
)
def test_patch_rejects_invalid_or_protected_fields(
    client: TestClient, changes: dict[str, object]
) -> None:
    response = client.patch(f"{WORKOUTS}/1", headers=_authorization(1), json=changes)

    assert response.status_code == 422
    assert response.json()["detail"]


@pytest.mark.parametrize(
    "bounds",
    [
        {"to": WEEK["to"]},
        {"from": WEEK["from"]},
        WEEK | {"from": "2026-03-23T00:00:00"},
        WEEK | {"to": "1774821600"},
        WEEK | {"from": "2026-03-30T01:00:00+03:00"},
        WEEK | {"from": "2026-03-30T01:00:01+03:00"},
    ],
)
def test_list_rejects_missing_naive_or_unordered_boundaries(
    client: TestClient, bounds: dict[str, str]
) -> None:
    response = client.get(EVENTS, headers=_authorization(1), params=bounds)

    assert response.status_code == 422
    assert response.json()["detail"]


@pytest.fixture
def local_postgres_url() -> URL:
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to a disposable local PostgreSQL database.")
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        pytest.fail("TEST_DATABASE_URL must use PostgreSQL.")
    if (
        url.host not in {"127.0.0.1", "::1", "localhost"}
        or {"host", "hostaddr", "service"}.intersection(url.query)
        or not url.database
    ):
        pytest.skip("Calendar integration tests require a dedicated loopback PostgreSQL database.")
    if _is_same_database(database_url):
        pytest.skip("TEST_DATABASE_URL matches DATABASE_URL; refusing shared-database access.")
    return url


@pytest.fixture
def postgres_sessions(local_postgres_url: URL) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(local_postgres_url, poolclass=NullPool, pool_pre_ping=True)
    try:
        yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    finally:
        engine.dispose()


@pytest.fixture
def postgres_client(
    postgres_sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    def override_get_db() -> Iterator[Session]:
        with postgres_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_get_db)
    with TestClient(app) as test_client:
        yield test_client


def _new_client_user() -> User:
    return User(
        email=f"gymflow-calendar-{uuid4().hex}@example.com",
        password_hash="unused-password-hash",
        first_name="Calendar",
        last_name="Client",
        role=UserRole.CLIENT,
    )


@pytest.fixture
def users(postgres_sessions: sessionmaker[Session]) -> Iterator[tuple[int, int]]:
    with postgres_sessions.begin() as db:
        owner, other = _new_client_user(), _new_client_user()
        db.add_all([owner, other])
        db.flush()
        user_ids = (owner.id, other.id)
    try:
        yield user_ids
    finally:
        with postgres_sessions.begin() as db:
            db.execute(delete(User).where(User.id.in_(user_ids)))


def _create(client: TestClient, user_id: int, **changes: str) -> dict:
    response = client.post(WORKOUTS, headers=_authorization(user_id), json=WORKOUT | changes)
    assert response.status_code == 201
    return response.json()


def _list(client: TestClient, user_id: int, bounds: dict[str, str] = WEEK) -> list[dict]:
    response = client.get(EVENTS, headers=_authorization(user_id), params=bounds)
    assert response.status_code == 200
    return response.json()


def _utc_datetime(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    assert result.utcoffset() == timedelta(0)
    return result


@pytest.mark.integration
def test_client_without_coach_membership_completes_persisted_workout_lifecycle(
    postgres_client: TestClient, postgres_sessions: sessionmaker[Session], users: tuple[int, int]
) -> None:
    owner, _ = users
    headers = _authorization(owner)
    with postgres_sessions() as db:
        user = db.get_one(User, owner)
        assert user.role is UserRole.CLIENT
        assert user.memberships == []
    assert _list(postgres_client, owner) == []

    created = _create(postgres_client, owner)
    workout_id = created["id"]
    path = f"{WORKOUTS}/{workout_id}"
    assert created["created_by_user_id"] == owner
    assert created["title"] == "Front lever"
    assert created["description"] == WORKOUT["description"]
    assert _utc_datetime(created["starts_at"]) == datetime.fromisoformat(WORKOUT["starts_at"])
    assert _utc_datetime(created["ends_at"]) == datetime.fromisoformat(WORKOUT["ends_at"])
    with postgres_sessions() as db:
        stored = db.get_one(PlannedWorkout, workout_id)
        assert stored.created_by_user_id == owner
        assert stored.starts_at == _utc_datetime(created["starts_at"])
        assert stored.ends_at == _utc_datetime(created["ends_at"])
    assert _list(postgres_client, owner) == [
        created | {"kind": "planned_workout", "can_edit": True, "can_delete": True}
    ]

    rejected = postgres_client.patch(
        path, headers=headers, json={"ends_at": created["starts_at"], "title": "Do not persist"}
    )
    assert rejected.status_code == 422
    assert _list(postgres_client, owner)[0]["title"] == created["title"]

    response = postgres_client.patch(
        path,
        headers=headers,
        json={"starts_at": "2026-03-26T18:15:00+02:00", "description": None},
    )
    assert response.status_code == 200
    rescheduled = response.json()
    assert rescheduled["title"] == created["title"]
    assert rescheduled["description"] is None
    assert _utc_datetime(rescheduled["starts_at"]) == datetime.fromisoformat("2026-03-26T16:15Z")
    assert rescheduled["ends_at"] == created["ends_at"]

    response = postgres_client.patch(path, headers=headers, json={"title": "  Rows  "})
    assert response.status_code == 200
    updated = response.json()
    assert updated["title"] == "Rows"
    assert updated["starts_at"] == rescheduled["starts_at"]
    assert updated["created_at"] == created["created_at"]
    assert _utc_datetime(updated["updated_at"]) > _utc_datetime(created["updated_at"])
    with postgres_sessions() as db:
        stored = db.get_one(PlannedWorkout, workout_id)
        assert stored.title == updated["title"]
        assert stored.description is None
        assert stored.starts_at == _utc_datetime(updated["starts_at"])
        assert stored.ends_at == _utc_datetime(created["ends_at"])

    response = postgres_client.delete(path, headers=headers)
    assert response.status_code == 204
    assert response.content == b""
    with postgres_sessions() as db:
        assert db.get(PlannedWorkout, workout_id) is None
    assert _list(postgres_client, owner) == []
    assert (
        postgres_client.patch(path, headers=headers, json={"title": "Missing"}).status_code == 404
    )
    assert postgres_client.delete(path, headers=headers).status_code == 404


@pytest.mark.integration
def test_calendar_filters_half_open_ranges_and_sorts_overlapping_events(
    postgres_client: TestClient, users: tuple[int, int]
) -> None:
    owner, _ = users
    crossing = _create(
        postgres_client,
        owner,
        starts_at="2026-03-29T23:45:00+02:00",
        ends_at="2026-03-30T00:15:00+02:00",
    )
    earliest = _create(postgres_client, owner)
    same_start = _create(postgres_client, owner, starts_at="2026-03-26T16:00:00Z")
    _create(
        postgres_client, owner, starts_at="2026-03-22T22:30:00Z", ends_at="2026-03-22T23:00:00Z"
    )
    starts_at_boundary = _create(
        postgres_client, owner, starts_at="2026-03-29T22:00:00Z", ends_at="2026-03-29T22:30:00Z"
    )
    next_week = {"from": WEEK["to"], "to": "2026-04-06T00:00:00+02:00"}
    assert [event["id"] for event in _list(postgres_client, owner)] == [
        earliest["id"],
        same_start["id"],
        crossing["id"],
    ]
    assert [event["id"] for event in _list(postgres_client, owner, next_week)] == [
        crossing["id"],
        starts_at_boundary["id"],
    ]


@pytest.mark.integration
def test_calendar_permissions_hide_other_users_workouts(
    postgres_client: TestClient, postgres_sessions: sessionmaker[Session], users: tuple[int, int]
) -> None:
    owner, other = users
    created = _create(postgres_client, owner)
    path = f"{WORKOUTS}/{created['id']}"
    assert _list(postgres_client, other) == []
    other_event = _create(postgres_client, other)
    assert [event["id"] for event in _list(postgres_client, other)] == [other_event["id"]]
    assert [event["id"] for event in _list(postgres_client, owner)] == [created["id"]]

    headers = _authorization(other)
    assert (
        postgres_client.patch(path, headers=headers, json={"title": "Intruder"}).status_code == 404
    )
    assert postgres_client.delete(path, headers=headers).status_code == 404
    with postgres_sessions() as db:
        stored = db.get_one(PlannedWorkout, created["id"])
        assert stored.created_by_user_id == owner
        assert stored.title == created["title"]


@pytest.mark.integration
def test_concurrent_partial_patches_cannot_break_the_stored_interval(
    postgres_client: TestClient, postgres_sessions: sessionmaker[Session], users: tuple[int, int]
) -> None:
    owner, _ = users
    created = _create(postgres_client, owner)
    ready = Barrier(2, timeout=10)

    def patch(changes: dict[str, str]) -> Response:
        ready.wait()
        return postgres_client.patch(
            f"{WORKOUTS}/{created['id']}", headers=_authorization(owner), json=changes
        )

    # Each change fits the original interval, but the two changes conflict.
    with ThreadPoolExecutor(max_workers=2) as pool:
        start = pool.submit(patch, {"starts_at": "2026-03-26T16:30:00Z"})
        end = pool.submit(patch, {"ends_at": "2026-03-26T16:15:00Z"})
        responses = [start.result(timeout=15), end.result(timeout=15)]

    assert sorted(response.status_code for response in responses) == [200, 422]
    successful = next(response.json() for response in responses if response.status_code == 200)
    with postgres_sessions() as db:
        stored = db.get_one(PlannedWorkout, created["id"])
        assert stored.starts_at < stored.ends_at
        assert stored.starts_at == _utc_datetime(successful["starts_at"])
        assert stored.ends_at == _utc_datetime(successful["ends_at"])


@pytest.mark.integration
def test_postgresql_rejects_an_invalid_interval_outside_the_api(
    postgres_client: TestClient, postgres_sessions: sessionmaker[Session], users: tuple[int, int]
) -> None:
    owner, _ = users
    created = _create(postgres_client, owner)
    workout_id = created["id"]

    with pytest.raises(IntegrityError) as error, postgres_sessions.begin() as db:
        db.execute(
            update(PlannedWorkout)
            .where(PlannedWorkout.id == workout_id)
            .values(ends_at=PlannedWorkout.starts_at)
        )

    assert error.value.orig.diag.constraint_name == "ck_planned_workouts_interval"
    with postgres_sessions() as db:
        assert db.get_one(PlannedWorkout, workout_id).ends_at == _utc_datetime(created["ends_at"])


@pytest.mark.integration
def test_calendar_revision_round_trip_preserves_the_preexisting_schema_and_booking(
    local_postgres_url: URL, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent = "20261128_0002"
    revision = "20261206_0001"
    schema = f"calendar_migration_{uuid4().hex}"
    isolated_url = local_postgres_url.update_query_dict({"options": f"-csearch_path={schema}"})
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)
    monkeypatch.setattr(
        settings, "database_url_unpooled", isolated_url.render_as_string(hide_password=False)
    )
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    engine = create_engine(local_postgres_url, poolclass=NullPool)
    isolated_engine = create_engine(isolated_url, poolclass=NullPool)
    try:
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        command.upgrade(config, parent)
        existing_tables = set(inspect(isolated_engine).get_table_names())
        assert "planned_workouts" not in existing_tables
        legacy_users = Table("users", MetaData(), autoload_with=isolated_engine)
        with Session(isolated_engine) as db, db.begin():
            user = _new_client_user()
            user_id = db.scalar(
                legacy_users.insert()
                .values(
                    email=user.email,
                    password_hash=user.password_hash,
                    first_name=user.first_name,
                    last_name=user.last_name,
                    role=user.role,
                )
                .returning(legacy_users.c.id)
            )
            class_type = ClassType(name="Mobility", duration_minutes=45, default_capacity=8)
            class_session = ClassSession(
                trainer_id=user_id,
                class_type=class_type,
                starts_at=datetime.fromisoformat(WORKOUT["starts_at"]),
                ends_at=datetime.fromisoformat(WORKOUT["ends_at"]),
                capacity=8,
            )
            booking = Booking(user_id=user_id, class_session=class_session)
            db.add(booking)
            db.flush()
            booking_id = booking.id

        command.upgrade(config, revision)
        assert set(inspect(isolated_engine).get_table_names()) == existing_tables | {
            "planned_workouts"
        }
        legacy_workouts = Table("planned_workouts", MetaData(), autoload_with=isolated_engine)
        with Session(isolated_engine) as db, db.begin():
            assert db.get_one(Booking, booking_id).class_session.class_type.name == "Mobility"
            db.execute(
                legacy_workouts.insert().values(
                    created_by_user_id=user_id,
                    title="Migrated workout",
                    starts_at=datetime.fromisoformat(WORKOUT["starts_at"]),
                    ends_at=datetime.fromisoformat(WORKOUT["ends_at"]),
                )
            )
        with Session(isolated_engine) as db:
            assert db.scalar(select(legacy_workouts.c.title)) == "Migrated workout"

        command.downgrade(config, parent)
        assert set(inspect(isolated_engine).get_table_names()) == existing_tables
        with Session(isolated_engine) as db:
            booking = db.get_one(Booking, booking_id)
            assert booking.user_id == user_id
            assert booking.class_session.class_type.name == "Mobility"
            assert booking.class_session.capacity == 8
    finally:
        isolated_engine.dispose()
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()
