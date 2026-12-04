from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def db_enum(enum_type: type[enum.Enum], name: str) -> Enum:
    return Enum(
        enum_type,
        name=name,
        values_callable=lambda values: [item.value for item in values],
    )


class UserRole(enum.StrEnum):
    client = "client"
    trainer = "trainer"
    admin = "admin"


class MembershipStatus(enum.StrEnum):
    active = "active"
    expired = "expired"
    cancelled = "cancelled"


class PaymentStatus(enum.StrEnum):
    pending = "pending"
    paid = "paid"
    failed = "failed"
    refunded = "refunded"


class PaymentMethod(enum.StrEnum):
    card = "card"
    cash = "cash"
    transfer = "transfer"
    simulated = "simulated"


class BookingStatus(enum.StrEnum):
    confirmed = "confirmed"
    waitlist = "waitlist"
    cancelled = "cancelled"
    attended = "attended"
    no_show = "no_show"


class CheckInMethod(enum.StrEnum):
    qr = "qr"
    manual = "manual"
    card = "card"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(30))
    birth_date: Mapped[date | None] = mapped_column(Date)
    role: Mapped[UserRole] = mapped_column(
        db_enum(UserRole, "user_role"), default=UserRole.client, server_default="client"
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    memberships: Mapped[list[Membership]] = relationship(back_populates="user")

    __table_args__ = (
        Index("ux_users_email_lower", func.lower(email), unique=True),
        Index("ix_users_role", "role"),
    )


class MembershipType(Base):
    __tablename__ = "membership_types"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    duration_days: Mapped[int] = mapped_column(Integer)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    max_entries: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("duration_days > 0", name="ck_membership_types_duration"),
        CheckConstraint("price >= 0", name="ck_membership_types_price"),
        CheckConstraint(
            "max_entries IS NULL OR max_entries > 0",
            name="ck_membership_types_entries",
        ),
    )


class Membership(Base):
    __tablename__ = "memberships"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    membership_type_id: Mapped[int] = mapped_column(ForeignKey("membership_types.id"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[MembershipStatus] = mapped_column(
        db_enum(MembershipStatus, "membership_status"),
        default=MembershipStatus.active,
        server_default="active",
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped[User] = relationship(back_populates="memberships")
    membership_type: Mapped[MembershipType] = relationship()

    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="ck_membership_dates"),
        Index("ix_memberships_status_end", "status", "end_date"),
    )


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    membership_id: Mapped[int | None] = mapped_column(
        ForeignKey("memberships.id", ondelete="SET NULL")
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(3), default="PLN", server_default="PLN")
    status: Mapped[PaymentStatus] = mapped_column(
        db_enum(PaymentStatus, "payment_status"),
        default=PaymentStatus.pending,
        server_default="pending",
    )
    method: Mapped[PaymentMethod] = mapped_column(
        db_enum(PaymentMethod, "payment_method"),
        default=PaymentMethod.simulated,
        server_default="simulated",
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_payments_amount"),
        Index("ix_payments_paid_at", "paid_at"),
    )


class ClassType(Base):
    __tablename__ = "class_types"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    duration_minutes: Mapped[int] = mapped_column(Integer)
    default_capacity: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint("duration_minutes > 0", name="ck_class_types_duration"),
        CheckConstraint("default_capacity > 0", name="ck_class_types_capacity"),
    )


class ClassSession(Base):
    __tablename__ = "class_sessions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    class_type_id: Mapped[int] = mapped_column(ForeignKey("class_types.id"))
    trainer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    capacity: Mapped[int] = mapped_column(Integer)
    room: Mapped[str | None] = mapped_column(String(50))
    is_cancelled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    class_type: Mapped[ClassType] = relationship()
    trainer: Mapped[User] = relationship()
    bookings: Mapped[list[Booking]] = relationship(back_populates="session")

    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ck_session_time"),
        CheckConstraint("capacity > 0", name="ck_session_capacity"),
        Index("ix_class_sessions_trainer", "trainer_id", "starts_at"),
    )


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("class_sessions.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[BookingStatus] = mapped_column(
        db_enum(BookingStatus, "booking_status"),
        default=BookingStatus.confirmed,
        server_default="confirmed",
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    session: Mapped[ClassSession] = relationship(back_populates="bookings")

    __table_args__ = (
        UniqueConstraint("session_id", "user_id", name="ux_booking_session_user"),
        Index("ix_bookings_session", "session_id", "status"),
    )


class CheckIn(Base):
    __tablename__ = "check_ins"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    membership_id: Mapped[int | None] = mapped_column(
        ForeignKey("memberships.id", ondelete="SET NULL")
    )
    checked_in_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    checked_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    method: Mapped[CheckInMethod] = mapped_column(
        db_enum(CheckInMethod, "checkin_method"),
        default=CheckInMethod.manual,
        server_default="manual",
    )

    __table_args__ = (
        CheckConstraint(
            "checked_out_at IS NULL OR checked_out_at >= checked_in_at",
            name="ck_checkout_after_checkin",
        ),
        Index("ix_check_ins_user_time", "user_id", "checked_in_at"),
    )
