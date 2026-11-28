from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.payments import CoachPurchaseResponse, PaymentErrorResponse
from app.services.memberships import ActiveCoachMembershipError
from app.services.payments import (
    CoachPlanUnavailableError,
    PurchaseUserUnavailableError,
    purchase_coach_membership,
)

router = APIRouter(prefix="/memberships", tags=["memberships"])


@router.post(
    "/coach/purchase",
    response_model=CoachPurchaseResponse,
    status_code=status.HTTP_201_CREATED,
    response_description="New simulated purchase completed.",
    responses={
        status.HTTP_200_OK: {
            "model": CoachPurchaseResponse,
            "description": "Replay of a completed purchase with its original details.",
        },
        status.HTTP_401_UNAUTHORIZED: {
            "model": PaymentErrorResponse,
            "description": "A valid Bearer access token is required.",
            "content": {
                "application/json": {"example": {"detail": "Could not validate credentials."}}
            },
        },
        status.HTTP_409_CONFLICT: {
            "model": PaymentErrorResponse,
            "description": "An unexpired Coach Membership is active or the plan is unavailable.",
            "content": {
                "application/json": {
                    "examples": {
                        "activeMembership": {
                            "value": {"detail": "An active Coach Membership already exists."}
                        },
                        "unavailablePlan": {
                            "value": {"detail": "Coach Membership plan is unavailable."}
                        },
                    }
                }
            },
        },
    },
    openapi_extra={
        "responses": {"422": {"description": "Idempotency-Key is missing or is not a UUID."}}
    },
)
def purchase_coach(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[
        UUID,
        Header(
            alias="Idempotency-Key",
            description="Generate a UUID for a new purchase. Reuse it on retries of that purchase.",
            openapi_examples={
                "purchaseKey": {
                    "summary": "UUID to keep for retries",
                    "value": "334551a2-0236-448b-8b91-f7df9fa06727",
                }
            },
        ),
    ],
    response: Response,
) -> CoachPurchaseResponse:
    """Simulate a Coach Membership purchase with an empty request body.

    The server reads the price, currency, and duration from the active Coach plan.
    A simulated payment with status paid means the simulation succeeded. No money is collected.
    Reusing the UUID returns the original receipt, including after expiry or a plan change.
    Use GET /api/v1/users/me/membership to check current Coach entitlement.
    A fresh UUID can start a new period at or after expires_at.
    """
    try:
        purchase = purchase_coach_membership(
            db, user_id=current_user.id, idempotency_key=idempotency_key
        )
    except (ActiveCoachMembershipError, CoachPlanUnavailableError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PurchaseUserUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if purchase.replayed:
        response.status_code = status.HTTP_200_OK
    return CoachPurchaseResponse.model_validate(purchase)
