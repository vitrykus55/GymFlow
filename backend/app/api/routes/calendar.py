from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.api.dependencies import CurrentUser, Database
from app.api.schemas import SessionView
from app.db.models import Booking, BookingStatus, ClassSession

router = APIRouter(prefix="/calendar", tags=["calendar"])


def session_view(session: ClassSession, user_id: int, booked_count: int) -> SessionView:
    own_booking = next(
        (booking for booking in session.bookings if booking.user_id == user_id),
        None,
    )
    return SessionView(
        id=session.id,
        class_name=session.class_type.name,
        description=session.class_type.description,
        trainer_name=f"{session.trainer.first_name} {session.trainer.last_name}",
        starts_at=session.starts_at,
        ends_at=session.ends_at,
        room=session.room,
        capacity=session.capacity,
        booked_count=booked_count,
        spots_left=max(0, session.capacity - booked_count),
        my_booking_status=own_booking.status.value if own_booking else None,
    )


@router.get("/sessions", response_model=list[SessionView])
def list_sessions(
    user: CurrentUser,
    db: Database,
    start: Annotated[datetime, Query()],
    end: Annotated[datetime, Query()],
) -> list[SessionView]:
    if start.tzinfo is None or end.tzinfo is None or end <= start:
        raise HTTPException(status_code=422, detail="Use timezone-aware start and end dates")
    if (end - start).days > 35:
        raise HTTPException(status_code=422, detail="Calendar range cannot exceed 35 days")
    sessions = db.scalars(
        select(ClassSession)
        .options(
            joinedload(ClassSession.class_type),
            joinedload(ClassSession.trainer),
            joinedload(ClassSession.bookings),
        )
        .where(
            ClassSession.starts_at >= start,
            ClassSession.starts_at < end,
            ClassSession.is_cancelled.is_(False),
        )
        .order_by(ClassSession.starts_at)
    ).unique().all()
    result = []
    for session in sessions:
        confirmed = sum(booking.status == BookingStatus.confirmed for booking in session.bookings)
        result.append(session_view(session, user.id, confirmed))
    return result


@router.post(
    "/sessions/{session_id}/book",
    response_model=SessionView,
    status_code=status.HTTP_201_CREATED,
)
def book_session(session_id: int, user: CurrentUser, db: Database) -> SessionView:
    session = db.scalar(
        select(ClassSession)
        .options(
            joinedload(ClassSession.class_type),
            joinedload(ClassSession.trainer),
            joinedload(ClassSession.bookings),
        )
        .where(ClassSession.id == session_id)
        .with_for_update(of=ClassSession)
    )
    if session is None or session.is_cancelled:
        raise HTTPException(status_code=404, detail="This class is not available")
    if session.starts_at <= datetime.now(UTC):
        raise HTTPException(status_code=409, detail="This class has already started")

    existing = next((booking for booking in session.bookings if booking.user_id == user.id), None)
    if existing and existing.status in {BookingStatus.confirmed, BookingStatus.waitlist}:
        confirmed = sum(item.status == BookingStatus.confirmed for item in session.bookings)
        return session_view(session, user.id, confirmed)

    confirmed = sum(item.status == BookingStatus.confirmed for item in session.bookings)
    next_status = (
        BookingStatus.confirmed
        if confirmed < session.capacity
        else BookingStatus.waitlist
    )
    if existing:
        existing.status = next_status
        existing.cancelled_at = None
        existing.created_at = datetime.now(UTC)
    else:
        session.bookings.append(Booking(user_id=user.id, status=next_status))
    db.commit()
    db.refresh(session)
    confirmed = sum(item.status == BookingStatus.confirmed for item in session.bookings)
    return session_view(session, user.id, confirmed)


@router.delete("/sessions/{session_id}/book", response_model=SessionView)
def cancel_booking(session_id: int, user: CurrentUser, db: Database) -> SessionView:
    session = db.scalar(
        select(ClassSession)
        .options(
            joinedload(ClassSession.class_type),
            joinedload(ClassSession.trainer),
            joinedload(ClassSession.bookings),
        )
        .where(ClassSession.id == session_id)
        .with_for_update(of=ClassSession)
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Class not found")
    booking = next((item for item in session.bookings if item.user_id == user.id), None)
    if booking is None or booking.status not in {BookingStatus.confirmed, BookingStatus.waitlist}:
        raise HTTPException(status_code=404, detail="You do not have a booking for this class")
    if session.starts_at <= datetime.now(UTC):
        raise HTTPException(status_code=409, detail="A class that has started cannot be cancelled")

    was_confirmed = booking.status == BookingStatus.confirmed
    booking.status = BookingStatus.cancelled
    booking.cancelled_at = datetime.now(UTC)
    if was_confirmed:
        next_in_line = db.scalar(
            select(Booking)
            .where(Booking.session_id == session.id, Booking.status == BookingStatus.waitlist)
            .order_by(Booking.created_at)
            .with_for_update()
            .limit(1)
        )
        if next_in_line:
            next_in_line.status = BookingStatus.confirmed
            next_in_line.cancelled_at = None
    db.commit()
    db.refresh(session)
    confirmed = sum(item.status == BookingStatus.confirmed for item in session.bookings)
    return session_view(session, user.id, confirmed)
