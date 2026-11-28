from datetime import UTC
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict

from app.models.enums import PaymentMethod, PaymentStatus

UTCDateTime = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]


class PaymentDetails(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    amount: Decimal
    currency: str
    method: PaymentMethod
    status: PaymentStatus
    paid_at: UTCDateTime | None


class PurchasePaymentResponse(PaymentDetails):
    paid_at: UTCDateTime


class PurchaseMembershipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    starts_at: UTCDateTime
    expires_at: UTCDateTime


class CoachPurchaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    payment: PurchasePaymentResponse
    membership: PurchaseMembershipResponse


class PaymentHistoryItem(PaymentDetails):
    membership_id: int | None
    created_at: UTCDateTime


class PaymentHistoryResponse(BaseModel):
    items: list[PaymentHistoryItem]
    limit: int
    offset: int
    has_more: bool
