import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta, tzinfo
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, delete, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.api.deps import get_current_coach
from app.api.routes import users
from app.core import security
from app.db.session import get_db
from app.main import app
from app.models.enums import MembershipStatus, UserRole
from app.models.membership import Membership
from app.models.membership_type import MembershipType
from app.models.user import User
from app.services import memberships
from tests.test_postgresql_integration import _is_same_database

pytestmark = pytest.mark.integration
STARTS_AT = datetime(2026, 11, 20, 12, tzinfo=UTC)
EXPIRES_AT = STARTS_AT + timedelta(days=30)
ONE_MICROSECOND = timedelta(microseconds=1)
type MembershipClock = Callable[[datetime, timedelta], None]


@pytest.fixture
def postgres_sessions() -> Iterator[sessionmaker[Session]]:
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to a dedicated PostgreSQL test database.")
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        pytest.fail("TEST_DATABASE_URL must use PostgreSQL.")
    if _is_same_database(database_url):
        pytest.skip("TEST_DATABASE_URL matches DATABASE_URL; refusing shared-database writes.")

    engine = create_engine(url, poolclass=NullPool, pool_pre_ping=True)
    try:
        yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    finally:
        engine.dispose()


@pytest.fixture
def user_id(postgres_sessions: sessionmaker[Session]) -> Iterator[int]:
    with postgres_sessions.begin() as db:
        user = User(
            email=f"gymflow-membership-{uuid4().hex}@example.com",
            password_hash="unused-password-hash",
            first_name="Integration",
            last_name="Client",
            role=UserRole.CLIENT,
        )
        db.add(user)
        db.flush()
        user_id = user.id
    try:
        yield user_id
    finally:
        with postgres_sessions.begin() as db:
            db.execute(delete(User).where(User.id == user_id))


@pytest.fixture
def coach_type_id(postgres_sessions: sessionmaker[Session]) -> int:
    with postgres_sessions() as db:
        coach_type_id = db.scalar(select(MembershipType.id).where(MembershipType.code == "coach"))
        assert coach_type_id is not None
        return coach_type_id


@pytest.fixture
def client(
    postgres_sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setattr(
        security.settings,
        "jwt_secret_key",
        SecretStr("test-jwt-secret-key-that-is-at-least-32-characters-long"),
    )

    def override_get_db() -> Iterator[Session]:
        with postgres_sessions() as db:
            yield db
            assert not db.dirty, "Membership reads must not mutate ORM records."

    monkeypatch.setitem(app.dependency_overrides, get_db, override_get_db)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def freeze_membership_clock(monkeypatch: pytest.MonkeyPatch) -> MembershipClock:
    def freeze(instant: datetime, tick: timedelta) -> None:
        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz: tzinfo | None = None) -> datetime:
                nonlocal instant
                result = instant
                instant += tick
                assert tz is UTC
                return result

        monkeypatch.setattr(memberships, "datetime", FrozenDateTime)
        monkeypatch.setattr(users, "datetime", FrozenDateTime)

    return freeze


def _authorization_header(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {security.create_access_token(user_id)}"}


def test_catalog_exposes_seeded_coach_configuration_and_excludes_inactive_types(
    postgres_sessions: sessionmaker[Session], client: TestClient
) -> None:
    inactive_code = f"retired-{uuid4().hex}"
    with postgres_sessions.begin() as db:
        db.add(
            MembershipType(code=inactive_code, name=inactive_code, currency="PLN", is_active=False)
        )

    try:
        response = client.get("/api/v1/membership-types")
        assert response.status_code == 200
        plans = {plan["code"]: plan for plan in response.json()}
        assert inactive_code not in plans
        assert plans["coach"]["price"] == "3.00"
        assert plans["coach"]["currency"] == "USD"
        assert plans["coach"]["duration_days"] == 30
    finally:
        with postgres_sessions.begin() as db:
            db.execute(delete(MembershipType).where(MembershipType.code == inactive_code))


def test_first_and_repeat_activation_preserve_the_original_period(
    postgres_sessions: sessionmaker[Session],
    user_id: int,
    freeze_membership_clock: MembershipClock,
) -> None:
    freeze_membership_clock(STARTS_AT, timedelta(0))
    with postgres_sessions() as db:
        original = memberships.activate_coach_membership(
            db, user_id=user_id, starts_at=STARTS_AT, expires_at=EXPIRES_AT
        )
        original_id = original.id

    later_start = STARTS_AT + timedelta(days=1)
    freeze_membership_clock(later_start, timedelta(0))
    with postgres_sessions() as db:
        repeated = memberships.activate_coach_membership(
            db, user_id=user_id, starts_at=later_start, expires_at=EXPIRES_AT + timedelta(days=1)
        )
        assert repeated.id == original_id
        assert repeated.starts_at == STARTS_AT
        assert repeated.expires_at == EXPIRES_AT

    with postgres_sessions() as db:
        user = db.get_one(User, user_id)
        assert user.role is UserRole.COACH
        assert len(user.memberships) == 1
        assert user.memberships[0].status is MembershipStatus.ACTIVE


@pytest.mark.parametrize("use_pending", [False, True], ids=["new-row", "pending-row"])
def test_reactivation_under_partial_unique_index_is_rollback_safe(
    postgres_sessions: sessionmaker[Session],
    user_id: int,
    coach_type_id: int,
    freeze_membership_clock: MembershipClock,
    use_pending: bool,
) -> None:
    with postgres_sessions.begin() as db:
        indexes = inspect(db.connection()).get_indexes("memberships")
        index = next(
            index for index in indexes if index["name"] == "uq_memberships_active_user_type"
        )
        assert index["unique"]
        assert "status = 'active'" in index["dialect_options"]["postgresql_where"]

        pending_id = None
        if use_pending:
            pending = Membership(
                user_id=user_id,
                membership_type_id=coach_type_id,
                starts_at=STARTS_AT,
                expires_at=EXPIRES_AT,
                status=MembershipStatus.PENDING,
            )
            db.add(pending)
            # The pending row comes first in primary key order.
            db.flush()
            pending_id = pending.id

        previous = Membership(
            user_id=user_id,
            membership_type_id=coach_type_id,
            starts_at=STARTS_AT,
            expires_at=EXPIRES_AT,
            status=MembershipStatus.ACTIVE,
            updated_at=STARTS_AT,
        )
        db.add(previous)
        db.flush()
        previous_id = previous.id

    freeze_membership_clock(EXPIRES_AT, timedelta(0))
    next_expiry = EXPIRES_AT + timedelta(days=30)

    def reactivate(db: Session) -> int:
        pending = db.get_one(Membership, pending_id) if pending_id is not None else None
        activated = memberships.activate_coach_membership_in_transaction(
            db,
            user_id=user_id,
            starts_at=EXPIRES_AT,
            expires_at=next_expiry,
            pending_membership=pending,
        )
        assert activated.id != previous_id
        assert activated.status is MembershipStatus.ACTIVE
        if pending_id is not None:
            assert activated.id == pending_id
        return activated.id

    with postgres_sessions() as db:
        reactivate(db)
        assert db.get_one(Membership, previous_id).status is MembershipStatus.EXPIRED
        assert db.get_one(User, user_id).role is UserRole.COACH
        db.rollback()

    with postgres_sessions() as db:
        user = db.get_one(User, user_id)
        assert user.role is UserRole.CLIENT
        assert {record.id for record in user.memberships} == (
            {previous_id} if pending_id is None else {previous_id, pending_id}
        )
        previous = db.get_one(Membership, previous_id)
        assert previous.status is MembershipStatus.ACTIVE
        assert previous.starts_at == STARTS_AT
        assert previous.expires_at == EXPIRES_AT
        assert previous.updated_at == STARTS_AT
        if pending_id is not None:
            pending = db.get_one(Membership, pending_id)
            assert pending.status is MembershipStatus.PENDING
            assert pending.starts_at == STARTS_AT
            assert pending.expires_at == EXPIRES_AT

    with postgres_sessions.begin() as db:
        activated_id = reactivate(db)

    with postgres_sessions() as db:
        assert db.get_one(User, user_id).role is UserRole.COACH
        assert db.get_one(Membership, previous_id).status is MembershipStatus.EXPIRED
        activated = db.get_one(Membership, activated_id)
        assert activated.status is MembershipStatus.ACTIVE
        assert activated.starts_at == EXPIRES_AT
        assert activated.expires_at == next_expiry


@pytest.mark.parametrize(
    ("instant", "expected_status", "entitled"),
    [
        (EXPIRES_AT - ONE_MICROSECOND, "active", True),
        (EXPIRES_AT, "expired", False),
    ],
    ids=["before-expiry", "at-expiry"],
)
def test_membership_response_and_coach_access_share_the_expiration_boundary(
    postgres_sessions: sessionmaker[Session],
    user_id: int,
    client: TestClient,
    freeze_membership_clock: MembershipClock,
    instant: datetime,
    expected_status: str,
    entitled: bool,
) -> None:
    freeze_membership_clock(STARTS_AT, timedelta(0))
    with postgres_sessions() as db:
        membership = memberships.activate_coach_membership(
            db, user_id=user_id, starts_at=STARTS_AT, expires_at=EXPIRES_AT
        )
        membership_id = membership.id

    # A second time read during the request would cross expiry in the first case.
    freeze_membership_clock(instant, ONE_MICROSECOND)
    response = client.get("/api/v1/users/me/membership", headers=_authorization_header(user_id))
    assert response.status_code == 200
    body = response.json()
    assert body["membership"]["id"] == membership_id
    assert body["membership"]["status"] == expected_status
    assert body["membership"]["membership_type"]["currency"] == "USD"
    assert body["has_active_coach_membership"] is entitled

    freeze_membership_clock(instant, timedelta(0))
    with postgres_sessions() as db:
        user = db.get_one(User, user_id)
        assert user.role is UserRole.COACH
        assert db.get_one(Membership, membership_id).status is MembershipStatus.ACTIVE
        if entitled:
            assert get_current_coach(user, db) is user
        else:
            with pytest.raises(HTTPException) as exc:
                get_current_coach(user, db)
            assert exc.value.status_code == 403
            assert exc.value.detail == "An active Coach Membership is required."


def test_membership_response_is_empty_without_a_membership(
    client: TestClient, user_id: int
) -> None:
    response = client.get("/api/v1/users/me/membership", headers=_authorization_header(user_id))
    assert response.status_code == 200
    assert response.json() == {"membership": None, "has_active_coach_membership": False}


@pytest.mark.parametrize("latest_status", [MembershipStatus.PENDING, MembershipStatus.CANCELLED])
def test_latest_record_preserves_its_status_when_another_record_grants_coach_access(
    postgres_sessions: sessionmaker[Session],
    user_id: int,
    coach_type_id: int,
    client: TestClient,
    freeze_membership_clock: MembershipClock,
    latest_status: MembershipStatus,
) -> None:
    with postgres_sessions.begin() as db:
        latest = Membership(
            user_id=user_id,
            membership_type_id=coach_type_id,
            starts_at=STARTS_AT,
            expires_at=EXPIRES_AT,
            status=latest_status,
            created_at=STARTS_AT + timedelta(days=1),
        )
        db.add(latest)
        db.flush()
        latest_id = latest.id
        db.add(
            Membership(
                user_id=user_id,
                membership_type_id=coach_type_id,
                starts_at=STARTS_AT,
                expires_at=EXPIRES_AT + timedelta(days=1),
                status=MembershipStatus.ACTIVE,
                created_at=STARTS_AT,
            )
        )

    freeze_membership_clock(EXPIRES_AT, timedelta(0))
    response = client.get("/api/v1/users/me/membership", headers=_authorization_header(user_id))
    assert response.status_code == 200
    body = response.json()
    assert body["membership"]["id"] == latest_id
    assert body["membership"]["status"] == latest_status.value
    assert body["has_active_coach_membership"] is True
