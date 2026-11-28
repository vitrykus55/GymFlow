from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.enums import MembershipStatus
from app.models.membership import Membership
from app.models.payment import Payment
from app.models.user import User
from app.schemas.memberships import CurrentMembershipResponse, UserMembershipResponse
from app.schemas.payments import PaymentErrorResponse, PaymentHistoryItem, PaymentHistoryResponse
from app.schemas.users import UpdateUserProfileRequest, UserProfileResponse
from app.services.auth import EmailAlreadyRegisteredError
from app.services.memberships import has_active_coach_membership
from app.services.users import update_user_profile

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserProfileResponse)
def get_current_user_profile(
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserProfileResponse:
    return UserProfileResponse.model_validate(current_user)


@router.get("/me/membership", response_model=CurrentMembershipResponse)
def get_current_user_membership(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CurrentMembershipResponse:
    """Return the latest membership by creation time, or null.

    A membership stored as active is returned as expired at or after expires_at.
    The has_active_coach_membership flag independently indicates whether a Coach
    entitlement is valid at the same instant, including starts_at and excluding expires_at.
    """
    now = datetime.now(UTC)
    membership = db.scalar(
        select(Membership)
        .options(joinedload(Membership.membership_type))
        .where(Membership.user_id == current_user.id)
        .order_by(Membership.created_at.desc(), Membership.id.desc())
        .limit(1)
    )
    membership_response = None
    if membership is not None:
        membership_response = UserMembershipResponse.model_validate(membership)
        if membership.status is MembershipStatus.ACTIVE and membership.expires_at <= now:
            membership_response.status = MembershipStatus.EXPIRED

    return CurrentMembershipResponse(
        membership=membership_response,
        has_active_coach_membership=has_active_coach_membership(
            db, user_id=current_user.id, now=now
        ),
    )


@router.get(
    "/me/payments",
    response_model=PaymentHistoryResponse,
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": PaymentErrorResponse,
            "description": "A valid Bearer access token is required.",
        }
    },
)
def get_current_user_payments(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[
        int, Query(ge=1, le=100, description="Maximum number of items to return.")
    ] = 20,
    offset: Annotated[
        int, Query(ge=0, le=2_147_483_647, description="Number of items to skip.")
    ] = 0,
) -> PaymentHistoryResponse:
    """List the authenticated user's payments, newest first, with descending ID for ties.

    The response echoes limit and offset. When has_more is true, add limit to offset
    for the next page. An empty page has an empty items list. Older payment rows may
    have a null membership_id or paid_at.
    """
    payments = db.scalars(
        select(Payment)
        .where(Payment.user_id == current_user.id)
        .order_by(Payment.created_at.desc(), Payment.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return PaymentHistoryResponse(
        items=[PaymentHistoryItem.model_validate(payment) for payment in payments[:limit]],
        limit=limit,
        offset=offset,
        has_more=len(payments) > limit,
    )


@router.patch("/me", response_model=UserProfileResponse)
def update_current_user_profile(
    profile_update: UpdateUserProfileRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> UserProfileResponse:
    try:
        updated_user = update_user_profile(db, current_user, profile_update)
    except EmailAlreadyRegisteredError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered.",
        ) from exc
    return UserProfileResponse.model_validate(updated_user)
