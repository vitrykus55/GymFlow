from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.api.dependencies import CurrentUser, Database
from app.api.schemas import MembershipView, PaymentView, PlanView, PurchaseInput
from app.db.models import (
    Membership,
    MembershipStatus,
    MembershipType,
    Payment,
    PaymentMethod,
    PaymentStatus,
    User,
)

router = APIRouter(tags=["membership"])


@router.get("/membership/plans", response_model=list[PlanView])
def list_plans(db: Database) -> list[PlanView]:
    plans = db.scalars(
        select(MembershipType)
        .where(MembershipType.is_active.is_(True))
        .order_by(MembershipType.price)
    ).all()
    return [PlanView.model_validate(plan) for plan in plans]


@router.get("/membership/me", response_model=MembershipView | None)
def current_membership(user: CurrentUser, db: Database) -> MembershipView | None:
    today = date.today()
    membership = db.scalar(
        select(Membership)
        .options(joinedload(Membership.membership_type))
        .where(
            Membership.user_id == user.id,
            Membership.status == MembershipStatus.active,
            Membership.end_date >= today,
        )
        .order_by(Membership.end_date.desc(), Membership.id.desc())
    )
    if membership is None:
        return None
    return MembershipView(
        id=membership.id,
        plan_name=membership.membership_type.name,
        description=membership.membership_type.description,
        start_date=membership.start_date,
        end_date=membership.end_date,
        status=membership.status.value,
        days_remaining=(membership.end_date - today).days,
    )


@router.get("/membership/payments", response_model=list[PaymentView])
def payment_history(user: CurrentUser, db: Database) -> list[PaymentView]:
    rows = db.execute(
        select(Payment, MembershipType.name)
        .outerjoin(Membership, Payment.membership_id == Membership.id)
        .outerjoin(MembershipType, Membership.membership_type_id == MembershipType.id)
        .where(Payment.user_id == user.id)
        .order_by(Payment.created_at.desc())
        .limit(50)
    ).all()
    return [
        PaymentView(
            id=payment.id,
            plan_name=plan_name,
            amount=payment.amount,
            currency=payment.currency,
            status=payment.status.value,
            method=payment.method.value,
            paid_at=payment.paid_at,
        )
        for payment, plan_name in rows
    ]


@router.post(
    "/membership/purchase",
    response_model=MembershipView,
    status_code=status.HTTP_201_CREATED,
)
def purchase_plan(payload: PurchaseInput, user: CurrentUser, db: Database) -> MembershipView:
    plan = db.scalar(
        select(MembershipType).where(
            MembershipType.id == payload.plan_id,
            MembershipType.is_active.is_(True),
        )
    )
    if plan is None:
        raise HTTPException(status_code=404, detail="This plan is no longer available")

    today = date.today()
    # Serialize renewals for the same member so two near-simultaneous purchases
    # cannot create overlapping membership periods.
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    latest = db.scalar(
        select(Membership)
        .where(
            Membership.user_id == user.id,
            Membership.status == MembershipStatus.active,
            Membership.end_date >= today,
        )
        .order_by(Membership.end_date.desc(), Membership.id.desc())
        .with_for_update()
    )
    start_date = max(today, latest.end_date + timedelta(days=1)) if latest else today
    end_date = start_date + timedelta(days=plan.duration_days)
    membership = Membership(
        user_id=user.id,
        membership_type_id=plan.id,
        start_date=start_date,
        end_date=end_date,
        status=MembershipStatus.active,
    )
    db.add(membership)
    db.flush()
    db.add(
        Payment(
            user_id=user.id,
            membership_id=membership.id,
            amount=plan.price,
            currency="PLN",
            status=PaymentStatus.paid,
            method=PaymentMethod.simulated,
            paid_at=datetime.now(UTC),
        )
    )
    db.commit()
    db.refresh(membership)
    return MembershipView(
        id=membership.id,
        plan_name=plan.name,
        description=plan.description,
        start_date=membership.start_date,
        end_date=membership.end_date,
        status=membership.status.value,
        days_remaining=(membership.end_date - today).days,
    )
