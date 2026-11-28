from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.enums import PaymentMethod, PaymentStatus
from app.models.membership import Membership
from app.models.membership_type import COACH_MEMBERSHIP_CODE, MembershipType
from app.models.payment import Payment
from app.models.user import User
from app.services.memberships import activate_coach_membership_in_transaction


class CoachPlanUnavailableError(ValueError):
    """Raised when the Coach plan cannot be purchased."""


class PurchaseUserUnavailableError(LookupError):
    """Raised when the authenticated user is no longer active or present."""


@dataclass(frozen=True)
class CoachPurchase:
    payment: Payment
    membership: Membership
    replayed: bool


def purchase_coach_membership(db: Session, *, user_id: int, idempotency_key: UUID) -> CoachPurchase:
    """Complete or replay a purchase in the request session's transaction."""
    try:
        purchase = _prepare_coach_purchase(db, user_id=user_id, idempotency_key=idempotency_key)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return purchase


def _prepare_coach_purchase(db: Session, *, user_id: int, idempotency_key: UUID) -> CoachPurchase:
    # Authentication may have already loaded this user into the identity map.
    user = db.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None or not user.is_active:
        raise PurchaseUserUnavailableError

    payment = db.scalar(
        select(Payment)
        .options(joinedload(Payment.membership))
        .where(Payment.user_id == user_id, Payment.idempotency_key == idempotency_key)
    )
    if payment is not None:
        if (
            payment.membership is None
            or payment.method is not PaymentMethod.SIMULATED
            or payment.status is not PaymentStatus.PAID
            or payment.paid_at is None
        ):
            raise RuntimeError("Stored payment has no completed Coach purchase.")
        return CoachPurchase(payment=payment, membership=payment.membership, replayed=True)

    plan = db.scalar(
        select(MembershipType)
        .where(
            MembershipType.code == COACH_MEMBERSHIP_CODE,
            MembershipType.is_active.is_(True),
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if (
        plan is None
        or plan.price is None
        or not plan.price.is_finite()
        or plan.price < 0
        or plan.duration_days is None
        or plan.duration_days <= 0
        or len(plan.currency) != 3
        or not plan.currency.isascii()
        or not plan.currency.isalpha()
        or not plan.currency.isupper()
    ):
        raise CoachPlanUnavailableError("Coach Membership plan is unavailable.")

    now = datetime.now(UTC)
    try:
        expires_at = now + timedelta(days=plan.duration_days)
    except OverflowError as exc:
        raise CoachPlanUnavailableError("Coach Membership plan is unavailable.") from exc

    membership = activate_coach_membership_in_transaction(
        db,
        user_id=user_id,
        starts_at=now,
        expires_at=expires_at,
        reuse_active=False,
        now=now,
    )
    payment = Payment(
        user_id=user_id,
        membership=membership,
        amount=plan.price,
        currency=plan.currency,
        method=PaymentMethod.SIMULATED,
        status=PaymentStatus.PAID,
        paid_at=now,
        idempotency_key=idempotency_key,
    )
    db.add(payment)
    return CoachPurchase(payment=payment, membership=membership, replayed=False)
