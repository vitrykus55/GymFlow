from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, tzinfo
from decimal import Decimal
from threading import Event
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapper, Session, sessionmaker

from app.models.enums import MembershipStatus, UserRole
from app.models.membership import Membership
from app.models.payment import Payment
from app.models.user import User
from app.services import payments
from app.services.memberships import ActiveCoachMembershipError, activate_coach_membership
from tests.test_coach_membership_lifecycle_integration import (
    postgres_sessions as postgres_sessions,
)

pytestmark = pytest.mark.integration
PURCHASE_TIME = datetime(2026, 11, 28, 12, tzinfo=UTC)
WAIT_SECONDS = 10


@pytest.fixture
def payment_user_id(postgres_sessions: sessionmaker[Session]) -> Iterator[int]:
    with postgres_sessions.begin() as db:
        user = User(
            email=f"gymflow-purchase-{uuid4().hex}@example.com",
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
            db.execute(delete(Payment).where(Payment.user_id == user_id))
            db.execute(delete(User).where(User.id == user_id))


def _freeze_purchase_time(monkeypatch: pytest.MonkeyPatch, instant: datetime) -> None:
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            assert tz is UTC
            return instant

    monkeypatch.setattr(payments, "datetime", FrozenDateTime)


def _assert_waiting_for_user_lock(
    postgres_sessions: sessionmaker[Session], *, blocked_pid: int, blocking_pid: int
) -> None:
    deadline = monotonic() + WAIT_SECONDS
    with postgres_sessions() as db:
        while monotonic() < deadline:
            db.execute(text("SELECT pg_stat_clear_snapshot()"))
            activity = db.execute(
                text("SELECT pg_blocking_pids(pid), query FROM pg_stat_activity WHERE pid = :pid"),
                {"pid": blocked_pid},
            ).one_or_none()
            if activity is not None and blocking_pid in activity[0]:
                assert "FROM users" in activity[1]
                return
            sleep(0.01)
    pytest.fail("The second purchase did not wait for the first purchase's user lock.")


@pytest.mark.parametrize("same_key", [True, False], ids=["same-key", "different-key"])
def test_overlapping_purchases_serialize_on_the_user_row(
    postgres_sessions: sessionmaker[Session],
    payment_user_id: int,
    monkeypatch: pytest.MonkeyPatch,
    same_key: bool,
) -> None:
    _freeze_purchase_time(monkeypatch, PURCHASE_TIME)
    first_key = uuid4()
    second_key = first_key if same_key else uuid4()
    first_paused = Event()
    release_first = Event()
    first_pid: Future[int] = Future()
    second_pid: Future[int] = Future()

    def pause_before_payment(session: Session, *_: object) -> None:
        if any(isinstance(record, Payment) for record in session.new):
            first_paused.set()
            assert release_first.wait(2 * WAIT_SECONDS)

    def attempt(key: UUID, pid: Future[int], *, pause: bool = False) -> payments.CoachPurchase:
        with postgres_sessions() as db:
            db.execute(text("SET LOCAL statement_timeout = '25s'"))
            db.get_one(User, payment_user_id)
            backend_pid = db.scalar(text("SELECT pg_backend_pid()"))
            assert backend_pid is not None
            pid.set_result(backend_pid)
            if pause:
                event.listen(db, "before_flush", pause_before_payment)
            return payments.purchase_coach_membership(
                db, user_id=payment_user_id, idempotency_key=key
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(attempt, first_key, first_pid, pause=True)
        try:
            if not first_paused.wait(WAIT_SECONDS):
                first.result(timeout=WAIT_SECONDS)
                pytest.fail("The first purchase never reached the payment flush.")
            second = executor.submit(attempt, second_key, second_pid)
            _assert_waiting_for_user_lock(
                postgres_sessions,
                blocked_pid=second_pid.result(timeout=WAIT_SECONDS),
                blocking_pid=first_pid.result(timeout=WAIT_SECONDS),
            )
        finally:
            release_first.set()

        new_purchase = first.result(timeout=WAIT_SECONDS)
        assert new_purchase.replayed is False
        if same_key:
            replay = second.result(timeout=WAIT_SECONDS)
            assert replay.replayed is True
            assert replay.payment.id == new_purchase.payment.id
            assert replay.membership.id == new_purchase.membership.id
        else:
            with pytest.raises(ActiveCoachMembershipError):
                second.result(timeout=WAIT_SECONDS)

    with postgres_sessions() as db:
        user = db.get_one(User, payment_user_id)
        assert user.role is UserRole.COACH
        assert [record.id for record in user.payments] == [new_purchase.payment.id]
        assert [record.id for record in user.memberships] == [new_purchase.membership.id]
        assert user.payments[0].membership_id == user.memberships[0].id
        assert user.payments[0].idempotency_key == first_key


@pytest.mark.parametrize("reactivate", [False, True], ids=["first-purchase", "reactivation"])
def test_failed_payment_write_rolls_back_flushed_activation(
    postgres_sessions: sessionmaker[Session],
    payment_user_id: int,
    monkeypatch: pytest.MonkeyPatch,
    reactivate: bool,
) -> None:
    _freeze_purchase_time(monkeypatch, PURCHASE_TIME)
    previous = None
    if reactivate:
        with postgres_sessions() as db:
            previous = payments.purchase_coach_membership(
                db, user_id=payment_user_id, idempotency_key=uuid4()
            )
        _freeze_purchase_time(monkeypatch, previous.membership.expires_at)

    def reject_payment(_mapper: Mapper[Payment], connection: Connection, payment: Payment) -> None:
        role = connection.scalar(select(User.role).where(User.id == payment_user_id))
        assert role is UserRole.COACH
        status = connection.scalar(
            select(Membership.status).where(Membership.id == payment.membership_id)
        )
        assert status is MembershipStatus.ACTIVE
        if previous is not None:
            assert payment.membership_id != previous.membership.id
            previous_status = connection.scalar(
                select(Membership.status).where(Membership.id == previous.membership.id)
            )
            assert previous_status is MembershipStatus.EXPIRED
        # PostgreSQL rejects this value under the existing payments check constraint.
        payment.amount = Decimal("-1.00")

    event.listen(Payment, "before_insert", reject_payment)
    try:
        with postgres_sessions() as db:
            db.get_one(User, payment_user_id)  # Authentication has already opened the transaction.
            with pytest.raises(IntegrityError) as exc_info:
                payments.purchase_coach_membership(
                    db, user_id=payment_user_id, idempotency_key=uuid4()
                )
            assert exc_info.value.orig.diag.constraint_name == "ck_payments_amount"
            assert not db.in_transaction()
    finally:
        event.remove(Payment, "before_insert", reject_payment)

    with postgres_sessions() as db:
        user = db.get_one(User, payment_user_id)
        if previous is None:
            assert user.role is UserRole.CLIENT
            assert user.memberships == []
            assert user.payments == []
        else:
            assert user.role is UserRole.COACH
            assert [record.id for record in user.payments] == [previous.payment.id]
            assert [record.id for record in user.memberships] == [previous.membership.id]
            assert user.payments[0].membership_id == previous.membership.id
            restored = user.memberships[0]
            assert restored.status is MembershipStatus.ACTIVE
            assert restored.starts_at == previous.membership.starts_at
            assert restored.expires_at == previous.membership.expires_at
            assert restored.updated_at == previous.membership.updated_at


@pytest.mark.parametrize("starts_in_future", [False, True], ids=["current", "scheduled"])
def test_purchase_does_not_charge_an_entitlement_granted_without_payment(
    postgres_sessions: sessionmaker[Session],
    payment_user_id: int,
    monkeypatch: pytest.MonkeyPatch,
    starts_in_future: bool,
) -> None:
    _freeze_purchase_time(monkeypatch, PURCHASE_TIME)
    starts_at = PURCHASE_TIME + timedelta(days=1 if starts_in_future else -1)
    expires_at = starts_at + timedelta(days=30)
    with postgres_sessions() as db:
        existing = activate_coach_membership(
            db, user_id=payment_user_id, starts_at=starts_at, expires_at=expires_at
        )
        existing_id = existing.id

    with postgres_sessions() as db:
        with pytest.raises(ActiveCoachMembershipError):
            payments.purchase_coach_membership(db, user_id=payment_user_id, idempotency_key=uuid4())

    with postgres_sessions() as db:
        user = db.get_one(User, payment_user_id)
        assert user.payments == []
        assert [record.id for record in user.memberships] == [existing_id]
        assert user.memberships[0].status is MembershipStatus.ACTIVE
        assert user.memberships[0].starts_at == starts_at
        assert user.memberships[0].expires_at == expires_at
