from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from app.api.dependencies import CurrentAdmin, Database
from app.api.routes.calendar import session_view
from app.api.schemas import (
    ClassSessionCreate,
    ClassSessionUpdate,
    ClassTypeCreate,
    ClassTypeView,
    PlanCreate,
    PlanUpdate,
    PlanView,
    SessionView,
    TrainerCreate,
    UserView,
)
from app.core.security import hash_password
from app.db.models import (
    Booking,
    BookingStatus,
    ClassSession,
    ClassType,
    MembershipType,
    User,
    UserRole,
)

router = APIRouter(prefix="/admin", tags=["admin"])


def get_trainer(db: Database, trainer_id: int) -> User:
    trainer = db.scalar(select(User).where(User.id == trainer_id).with_for_update())
    if trainer is None or trainer.role != UserRole.trainer or not trainer.is_active:
        raise HTTPException(status_code=422, detail="Choose an active trainer account")
    return trainer


@router.get("/trainers", response_model=list[UserView])
def list_trainers(_: CurrentAdmin, db: Database) -> list[UserView]:
    trainers = db.scalars(
        select(User)
        .where(User.role == UserRole.trainer, User.is_active.is_(True))
        .order_by(User.last_name)
    ).all()
    return [
        UserView(
            id=trainer.id,
            email=trainer.email,
            first_name=trainer.first_name,
            last_name=trainer.last_name,
            role=trainer.role.value,
        )
        for trainer in trainers
    ]


@router.post("/trainers", response_model=UserView, status_code=status.HTTP_201_CREATED)
def create_trainer(payload: TrainerCreate, _: CurrentAdmin, db: Database) -> UserView:
    trainer = User(
        email=str(payload.email).strip().lower(),
        password_hash=hash_password(payload.password),
        first_name=payload.first_name.strip(),
        last_name=payload.last_name.strip(),
        role=UserRole.trainer,
        is_active=True,
    )
    db.add(trainer)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists",
        ) from exc
    db.refresh(trainer)
    return UserView(
        id=trainer.id,
        email=trainer.email,
        first_name=trainer.first_name,
        last_name=trainer.last_name,
        role=trainer.role.value,
    )


@router.get("/membership/plans", response_model=list[PlanView])
def list_all_plans(_: CurrentAdmin, db: Database) -> list[PlanView]:
    plans = db.scalars(select(MembershipType).order_by(MembershipType.price)).all()
    return [PlanView.model_validate(plan) for plan in plans]


@router.post("/membership/plans", response_model=PlanView, status_code=status.HTTP_201_CREATED)
def create_plan(payload: PlanCreate, _: CurrentAdmin, db: Database) -> PlanView:
    plan = MembershipType(**payload.model_dump())
    db.add(plan)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="A plan with this name already exists",
        ) from exc
    db.refresh(plan)
    return PlanView.model_validate(plan)


@router.patch("/membership/plans/{plan_id}", response_model=PlanView)
def update_plan(plan_id: int, payload: PlanUpdate, _: CurrentAdmin, db: Database) -> PlanView:
    plan = db.get(MembershipType, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Membership plan not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(plan, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A plan with this name already exists") from exc
    db.refresh(plan)
    return PlanView.model_validate(plan)


@router.post("/calendar/types", response_model=ClassTypeView, status_code=status.HTTP_201_CREATED)
def create_class_type(payload: ClassTypeCreate, _: CurrentAdmin, db: Database) -> ClassTypeView:
    class_type = ClassType(**payload.model_dump())
    db.add(class_type)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="A class type with this name already exists",
        ) from exc
    db.refresh(class_type)
    return ClassTypeView.model_validate(class_type)


@router.get("/calendar/types", response_model=list[ClassTypeView])
def list_class_types(_: CurrentAdmin, db: Database) -> list[ClassTypeView]:
    types = db.scalars(select(ClassType).order_by(ClassType.name)).all()
    return [ClassTypeView.model_validate(class_type) for class_type in types]


@router.post("/calendar/sessions", response_model=SessionView, status_code=status.HTTP_201_CREATED)
def create_class_session(
    payload: ClassSessionCreate,
    admin: CurrentAdmin,
    db: Database,
) -> SessionView:
    class_type = db.get(ClassType, payload.class_type_id)
    if class_type is None:
        raise HTTPException(status_code=404, detail="Class type not found")
    get_trainer(db, payload.trainer_id)
    conflict = db.scalar(
        select(ClassSession.id).where(
            ClassSession.trainer_id == payload.trainer_id,
            ClassSession.is_cancelled.is_(False),
            ClassSession.starts_at < payload.ends_at,
            ClassSession.ends_at > payload.starts_at,
        )
    )
    if conflict is not None:
        raise HTTPException(status_code=409, detail="This trainer already has a class at that time")

    session = ClassSession(**payload.model_dump())
    db.add(session)
    db.commit()
    session = db.scalar(
        select(ClassSession)
        .options(
            joinedload(ClassSession.class_type),
            joinedload(ClassSession.trainer),
            joinedload(ClassSession.bookings),
        )
        .where(ClassSession.id == session.id)
    )
    assert session is not None
    return session_view(session, admin.id, 0)


@router.patch("/calendar/sessions/{session_id}", response_model=SessionView)
def update_class_session(
    session_id: int,
    payload: ClassSessionUpdate,
    admin: CurrentAdmin,
    db: Database,
) -> SessionView:
    session = db.scalar(
        select(ClassSession)
        .options(joinedload(ClassSession.bookings))
        .where(ClassSession.id == session_id)
        .with_for_update(of=ClassSession)
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Class session not found")
    changes = payload.model_dump(exclude_unset=True)
    if "trainer_id" in changes and changes["trainer_id"] is not None:
        get_trainer(db, changes["trainer_id"])

    starts_at = changes.get("starts_at", session.starts_at)
    ends_at = changes.get("ends_at", session.ends_at)
    if starts_at.tzinfo is None or ends_at.tzinfo is None or ends_at <= starts_at:
        raise HTTPException(
            status_code=422,
            detail="Class end must be after its timezone-aware start",
        )
    capacity = changes.get("capacity", session.capacity)
    confirmed = sum(booking.status == BookingStatus.confirmed for booking in session.bookings)
    if capacity < confirmed:
        raise HTTPException(
            status_code=409,
            detail="Capacity cannot be lower than confirmed bookings",
        )

    trainer_id = changes.get("trainer_id", session.trainer_id)
    conflict = db.scalar(
        select(ClassSession.id).where(
            ClassSession.id != session.id,
            ClassSession.trainer_id == trainer_id,
            ClassSession.is_cancelled.is_(False),
            ClassSession.starts_at < ends_at,
            ClassSession.ends_at > starts_at,
        )
    )
    if conflict is not None and not changes.get("is_cancelled", False):
        raise HTTPException(status_code=409, detail="This trainer already has a class at that time")

    for field, value in changes.items():
        setattr(session, field, value)
    db.commit()
    db.refresh(session)
    # A cancelled class is hidden from the member calendar but retained for its booking history.
    session = db.scalar(
        select(ClassSession)
        .options(
            joinedload(ClassSession.class_type),
            joinedload(ClassSession.trainer),
            joinedload(ClassSession.bookings),
        )
        .where(ClassSession.id == session_id)
    )
    assert session is not None
    booked_count = db.scalar(
        select(func.count(Booking.id)).where(
            Booking.session_id == session.id,
            Booking.status == BookingStatus.confirmed,
        )
    ) or 0
    return session_view(session, admin.id, booked_count)


@router.delete("/calendar/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_class_session(session_id: int, _: CurrentAdmin, db: Database) -> None:
    session = db.get(ClassSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Class session not found")
    session.is_cancelled = True
    db.commit()
