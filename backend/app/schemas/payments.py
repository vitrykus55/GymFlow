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
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "payment": {
                        "id": 42,
                        "amount": "3.00",
                        "currency": "USD",
                        "method": "simulated",
                        "status": "paid",
                        "paid_at": "2026-11-28T12:00:00Z",
                    },
                    "membership": {
                        "id": 12,
                        "starts_at": "2026-11-28T12:00:00Z",
                        "expires_at": "2026-12-28T12:00:00Z",
                    },
                }
            ]
        },
    )

    payment: PurchasePaymentResponse
    membership: PurchaseMembershipResponse


class PaymentHistoryItem(PaymentDetails):
    membership_id: int | None
    created_at: UTCDateTime


class PaymentHistoryResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "items": [
                        {
                            "id": 42,
                            "membership_id": 12,
                            "amount": "3.00",
                            "currency": "USD",
                            "method": "simulated",
                            "status": "paid",
                            "paid_at": "2026-11-28T12:00:00Z",
                            "created_at": "2026-11-28T12:00:00Z",
                        }
                    ],
                    "limit": 20,
                    "offset": 0,
                    "has_more": False,
                }
            ]
        }
    )

    items: list[PaymentHistoryItem]
    limit: int
    offset: int
    has_more: bool


class PaymentErrorResponse(BaseModel):
    detail: str
