from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, tzinfo
from decimal import Decimal
from typing import Annotated
from uuid import UUID, uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_current_coach
from app.api.router import api_router
from app.api.routes import users
from app.core import security
from app.db.session import get_db
from app.models.enums import MembershipStatus, PaymentMethod, PaymentStatus, UserRole
from app.models.membership import Membership
from app.models.membership_type import COACH_MEMBERSHIP_CODE, MembershipType
from app.models.payment import Payment
from app.models.user import User
from app.services import memberships, payments
from tests.test_coach_membership_lifecycle_integration import (
    postgres_sessions as postgres_sessions,
)

pytestmark = pytest.mark.integration
PURCHASE_URL = "/api/v1/memberships/coach/purchase"
PAYMENTS_URL = "/api/v1/users/me/payments"
MEMBERSHIP_URL = "/api/v1/users/me/membership"
AUTH_ME_URL = "/api/v1/auth/me"
COACH_PROBE_URL = "/coach-probe"
STARTS_AT = datetime(2026, 11, 28, 12, tzinfo=UTC)
EXPIRES_AT = STARTS_AT + timedelta(days=30)


@pytest.fixture
def create_client(postgres_sessions: sessionmaker[Session]) -> Iterator[Callable[[], int]]:
    user_ids: list[int] = []

    def create() -> int:
        with postgres_sessions.begin() as db:
            user = User(
                email=f"gymflow-payment-{uuid4().hex}@example.com",
                password_hash="unused-password-hash",
                first_name="Payment",
                last_name="Client",
                role=UserRole.CLIENT,
            )
            db.add(user)
            db.flush()
            user_ids.append(user.id)
            return user.id

    yield create
    if user_ids:
        with postgres_sessions.begin() as db:
            db.execute(delete(Payment).where(Payment.user_id.in_(user_ids)))
            db.execute(delete(User).where(User.id.in_(user_ids)))


@pytest.fixture
def api(postgres_sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setattr(
        security.settings,
        "jwt_secret_key",
        SecretStr("test-jwt-secret-key-that-is-at-least-32-characters-long"),
    )
    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")

    def override_get_db() -> Iterator[Session]:
        with postgres_sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db

    @app.get(COACH_PROBE_URL)
    def coach_probe(
        coach: Annotated[User, Depends(get_current_coach)],
    ) -> dict[str, int]:
        return {"coach_id": coach.id}

    return app


@pytest.fixture
def client(api: FastAPI) -> Iterator[TestClient]:
    with TestClient(api) as client:
        yield client


@pytest.fixture
def freeze_clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[datetime], None]:
    instant = STARTS_AT

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            assert tz is UTC
            return instant

    def freeze(at: datetime) -> None:
        nonlocal instant
        instant = at

    monkeypatch.setattr(memberships, "datetime", FrozenDateTime)
    monkeypatch.setattr(payments, "datetime", FrozenDateTime)
    monkeypatch.setattr(users, "datetime", FrozenDateTime)
    return freeze


@contextmanager
def _temporary_coach_plan(
    api: FastAPI,
    postgres_sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    **changes: object,
) -> Iterator[None]:
    # The route sees the changed plan in a savepoint. The outer transaction
    # keeps the change private and rolls it back after the request.
    with postgres_sessions() as db:
        connection = db.connection()
        db.execute(
            update(MembershipType)
            .where(MembershipType.code == COACH_MEMBERSHIP_CODE)
            .values(**changes)
        )

        def override_get_db() -> Iterator[Session]:
            with Session(
                connection,
                autoflush=False,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            ) as request_db:
                yield request_db

        with monkeypatch.context() as patch:
            patch.setitem(api.dependency_overrides, get_db, override_get_db)
            yield


def _headers(user_id: int, key: UUID | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {security.create_access_token(user_id)}"}
    if key is not None:
        headers["Idempotency-Key"] = str(key)
    return headers


def _timestamp(instant: datetime) -> str:
    return instant.isoformat().replace("+00:00", "Z")


def test_purchase_grants_coach_access_until_expiry_and_allows_repurchase(
    client: TestClient,
    create_client: Callable[[], int],
    postgres_sessions: sessionmaker[Session],
    freeze_clock: Callable[[datetime], None],
) -> None:
    user_id = create_client()
    token = _headers(user_id)
    first_key = uuid4()
    second_key = uuid4()
    assert client.get(AUTH_ME_URL, headers=token).json()["role"] == "client"
    assert client.get(COACH_PROBE_URL, headers=token).status_code == 403

    first = client.post(PURCHASE_URL, headers=_headers(user_id, first_key))
    assert first.status_code == 201
    original = first.json()
    payment_id = original["payment"]["id"]
    membership_id = original["membership"]["id"]
    assert original == {
        "payment": {
            "id": payment_id,
            "amount": "3.00",
            "currency": "USD",
            "method": "simulated",
            "status": "paid",
            "paid_at": _timestamp(STARTS_AT),
        },
        "membership": {
            "id": membership_id,
            "starts_at": _timestamp(STARTS_AT),
            "expires_at": _timestamp(EXPIRES_AT),
        },
    }
    assert client.get(AUTH_ME_URL, headers=token).json()["role"] == "coach"
    assert client.get(COACH_PROBE_URL, headers=token).json() == {"coach_id": user_id}

    replay = client.post(PURCHASE_URL, headers=_headers(user_id, first_key))
    assert replay.status_code == 200
    assert replay.json() == original
    conflict = client.post(PURCHASE_URL, headers=_headers(user_id, second_key))
    assert conflict.status_code == 409
    assert conflict.json() == {"detail": "An active Coach Membership already exists."}
    with postgres_sessions() as db:
        (payment,) = db.scalars(select(Payment).where(Payment.user_id == user_id))
        (membership,) = db.scalars(select(Membership).where(Membership.user_id == user_id))
        assert payment.id == payment_id
        assert payment.idempotency_key == first_key
        assert payment.membership_id == membership.id == membership_id
        assert payment.amount == Decimal("3.00")
        assert payment.currency == "USD"
        assert payment.status is PaymentStatus.PAID
        assert payment.method is PaymentMethod.SIMULATED
        assert membership.expires_at == EXPIRES_AT

    freeze_clock(EXPIRES_AT - timedelta(microseconds=1))
    assert client.get(COACH_PROBE_URL, headers=token).status_code == 200
    before = client.get(MEMBERSHIP_URL, headers=token).json()
    assert before["membership"]["status"] == "active"
    assert before["has_active_coach_membership"] is True

    freeze_clock(EXPIRES_AT)
    denied = client.get(COACH_PROBE_URL, headers=token)
    assert denied.status_code == 403
    assert denied.json() == {"detail": "An active Coach Membership is required."}
    assert client.get(AUTH_ME_URL, headers=token).json()["role"] == "coach"
    expired = client.get(MEMBERSHIP_URL, headers=token).json()
    assert expired["membership"]["id"] == membership_id
    assert expired["membership"]["status"] == "expired"
    assert expired["has_active_coach_membership"] is False

    replay = client.post(PURCHASE_URL, headers=_headers(user_id, first_key))
    assert replay.status_code == 200
    assert replay.json() == original
    assert client.get(COACH_PROBE_URL, headers=token).status_code == 403

    second = client.post(PURCHASE_URL, headers=_headers(user_id, second_key))
    assert second.status_code == 201
    renewed = second.json()
    assert renewed["payment"]["id"] != payment_id
    assert renewed["membership"]["id"] != membership_id
    assert renewed["membership"]["starts_at"] == _timestamp(EXPIRES_AT)
    assert renewed["membership"]["expires_at"] == _timestamp(EXPIRES_AT + timedelta(days=30))
    assert client.get(COACH_PROBE_URL, headers=token).json() == {"coach_id": user_id}
    current = client.get(MEMBERSHIP_URL, headers=token).json()
    assert current["membership"]["id"] == renewed["membership"]["id"]
    assert current["membership"]["status"] == "active"
    assert current["has_active_coach_membership"] is True

    response = client.get(PAYMENTS_URL, headers=token)
    assert response.status_code == 200
    history = response.json()
    assert (history["limit"], history["offset"], history["has_more"]) == (20, 0, False)
    assert [item["id"] for item in history["items"]] == [renewed["payment"]["id"], payment_id]
    assert [item["membership_id"] for item in history["items"]] == [
        renewed["membership"]["id"],
        membership_id,
    ]
    with postgres_sessions() as db:
        assert db.get_one(Membership, membership_id).status is MembershipStatus.EXPIRED


def test_replay_uses_original_snapshot_and_idempotency_is_scoped_to_user(
    api: FastAPI,
    client: TestClient,
    create_client: Callable[[], int],
    postgres_sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    freeze_clock: Callable[[datetime], None],
) -> None:
    first_user = create_client()
    second_user = create_client()
    key = uuid4()
    freeze_clock(STARTS_AT)
    first = client.post(PURCHASE_URL, headers=_headers(first_user, key))
    assert first.status_code == 201

    with _temporary_coach_plan(
        api, postgres_sessions, monkeypatch, price=Decimal("7.50"), currency="EUR", duration_days=9
    ):
        replay = client.post(PURCHASE_URL, headers=_headers(first_user, key))
        assert replay.status_code == 200
        assert replay.json() == first.json()
        second = client.post(PURCHASE_URL, headers=_headers(second_user, key))
        assert second.status_code == 201
        assert second.json()["payment"]["id"] != first.json()["payment"]["id"]
        assert second.json()["payment"]["amount"] == "7.50"
        assert second.json()["payment"]["currency"] == "EUR"
        assert second.json()["membership"]["expires_at"] == _timestamp(
            STARTS_AT + timedelta(days=9)
        )
        for user_id, purchase in ((first_user, first), (second_user, second)):
            history = client.get(PAYMENTS_URL, headers=_headers(user_id))
            assert history.status_code == 200
            assert [item["id"] for item in history.json()["items"]] == [
                purchase.json()["payment"]["id"]
            ]


@pytest.mark.parametrize("method,url", [("POST", PURCHASE_URL), ("GET", PAYMENTS_URL)])
@pytest.mark.parametrize("authorization", [None, "Bearer invalid"], ids=["missing", "invalid"])
def test_payment_endpoints_require_authentication(
    client: TestClient, method: str, url: str, authorization: str | None
) -> None:
    headers = {"Idempotency-Key": str(uuid4())} if method == "POST" else {}
    if authorization is not None:
        headers["Authorization"] = authorization
    response = client.request(method, url, headers=headers)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("key", [None, "not-a-uuid"], ids=["missing", "malformed"])
def test_purchase_requires_a_uuid_key(
    client: TestClient, create_client: Callable[[], int], key: str | None
) -> None:
    headers = _headers(create_client())
    if key is not None:
        headers["Idempotency-Key"] = key
    response = client.post(PURCHASE_URL, headers=headers)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["header", "Idempotency-Key"]


@pytest.mark.parametrize(
    "changes",
    [
        {"code": "coach-disabled-for-test"},
        {"is_active": False},
        {"price": None},
        {"currency": ""},
        {"duration_days": None},
    ],
    ids=["missing", "inactive", "missing-price", "empty-currency", "missing-duration"],
)
def test_unavailable_plan_rejects_a_fresh_key_but_preserves_replay(
    api: FastAPI,
    client: TestClient,
    create_client: Callable[[], int],
    postgres_sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    freeze_clock: Callable[[datetime], None],
    changes: dict[str, object],
) -> None:
    buyer = create_client()
    new_client = create_client()
    key = uuid4()
    freeze_clock(STARTS_AT)
    original = client.post(PURCHASE_URL, headers=_headers(buyer, key))
    assert original.status_code == 201

    with _temporary_coach_plan(api, postgres_sessions, monkeypatch, **changes):
        response = client.post(PURCHASE_URL, headers=_headers(new_client, key))
        assert response.status_code == 409
        assert response.json() == {"detail": "Coach Membership plan is unavailable."}
        replay = client.post(PURCHASE_URL, headers=_headers(buyer, key))
        assert replay.status_code == 200
        assert replay.json() == original.json()


def test_payment_history_paginates_legacy_rows_with_deterministic_order(
    client: TestClient, create_client: Callable[[], int], postgres_sessions: sessionmaker[Session]
) -> None:
    user_id = create_client()
    token = _headers(user_id)
    empty = client.get(PAYMENTS_URL, headers=token)
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "limit": 20, "offset": 0, "has_more": False}

    with postgres_sessions.begin() as db:
        records = [
            Payment(
                user_id=user_id,
                amount=Decimal(amount),
                currency="PLN",
                method=PaymentMethod.CASH,
                status=PaymentStatus.PENDING,
                created_at=created_at,
            )
            for amount, created_at in [
                ("1.50", STARTS_AT),
                ("2.50", STARTS_AT),
                ("3.50", STARTS_AT - timedelta(days=1)),
            ]
        ]
        db.add_all(records)
        db.flush()
        first_id, second_id, older_id = (record.id for record in records)

    response = client.get(PAYMENTS_URL, headers=token, params={"limit": 1})
    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": second_id,
                "membership_id": None,
                "amount": "2.50",
                "currency": "PLN",
                "method": "cash",
                "status": "pending",
                "paid_at": None,
                "created_at": _timestamp(STARTS_AT),
            }
        ],
        "limit": 1,
        "offset": 0,
        "has_more": True,
    }
    page = client.get(PAYMENTS_URL, headers=token, params={"limit": 2, "offset": 1})
    assert page.status_code == 200
    assert [item["id"] for item in page.json()["items"]] == [first_id, older_id]
    assert (page.json()["limit"], page.json()["offset"], page.json()["has_more"]) == (2, 1, False)


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 2_147_483_648}]
)
def test_payment_history_validates_pagination(
    client: TestClient, create_client: Callable[[], int], params: dict[str, int]
) -> None:
    response = client.get(PAYMENTS_URL, headers=_headers(create_client()), params=params)
    assert response.status_code == 422
