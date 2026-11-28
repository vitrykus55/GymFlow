from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.payments import CoachPurchaseResponse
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
    responses={status.HTTP_200_OK: {"model": CoachPurchaseResponse}},
)
def purchase_coach(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    response: Response,
) -> CoachPurchaseResponse:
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
