from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class RegisterInput(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)


class LoginInput(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserView(BaseModel):
    id: int
    email: EmailStr
    first_name: str
    last_name: str
    role: str


class AuthView(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserView


class PlanView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    duration_days: int
    price: Decimal
    currency: str = "PLN"
    max_entries: int | None


class MembershipView(BaseModel):
    id: int
    plan_name: str
    description: str | None
    start_date: date
    end_date: date
    status: str
    days_remaining: int


class PaymentView(BaseModel):
    id: int
    plan_name: str | None
    amount: Decimal
    currency: str
    status: str
    method: str
    paid_at: datetime | None


class PurchaseInput(BaseModel):
    plan_id: int


class SessionView(BaseModel):
    id: int
    class_name: str
    description: str | None
    trainer_name: str
    starts_at: datetime
    ends_at: datetime
    room: str | None
    capacity: int
    booked_count: int
    spots_left: int
    my_booking_status: str | None


class PlanCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    duration_days: int = Field(gt=0)
    price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    max_entries: int | None = Field(default=None, gt=0)
    is_active: bool = True


class PlanUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = None
    duration_days: int | None = Field(default=None, gt=0)
    price: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    max_entries: int | None = Field(default=None, gt=0)
    is_active: bool | None = None

    @model_validator(mode="after")
    def reject_null_required_values(self) -> "PlanUpdate":
        for field in ("name", "duration_days", "price", "is_active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ClassTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    duration_minutes: int = Field(gt=0)
    default_capacity: int = Field(gt=0)


class ClassTypeView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    duration_minutes: int
    default_capacity: int


class TrainerCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)


class ClassSessionCreate(BaseModel):
    class_type_id: int
    trainer_id: int
    starts_at: datetime
    ends_at: datetime
    capacity: int = Field(gt=0)
    room: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def validate_time_range(self) -> "ClassSessionCreate":
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("Class start and end must include a timezone")
        if self.ends_at <= self.starts_at:
            raise ValueError("Class end must be after its start")
        return self


class ClassSessionUpdate(BaseModel):
    trainer_id: int | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    capacity: int | None = Field(default=None, gt=0)
    room: str | None = Field(default=None, max_length=50)
    is_cancelled: bool | None = None

    @model_validator(mode="after")
    def validate_time_range(self) -> "ClassSessionUpdate":
        for field in ("trainer_id", "starts_at", "ends_at", "capacity", "is_cancelled"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if self.starts_at is not None and self.starts_at.tzinfo is None:
            raise ValueError("Class start must include a timezone")
        if self.ends_at is not None and self.ends_at.tzinfo is None:
            raise ValueError("Class end must include a timezone")
        if (
            self.starts_at is not None
            and self.ends_at is not None
            and self.ends_at <= self.starts_at
        ):
            raise ValueError("Class end must be after its start")
        return self
