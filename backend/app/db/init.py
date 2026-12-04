"""Create the project tables and optionally load clearly marked demo content."""

import argparse
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.core.security import hash_password
from app.db.models import ClassSession, ClassType, MembershipType, User, UserRole
from app.db.session import Base, SessionLocal, engine


def seed_demo_content() -> None:
    with SessionLocal() as db:
        plans = db.scalars(select(MembershipType)).all()
        if not plans:
            db.add(
                MembershipType(
                    name="Demo 30 days",
                    description="Sample plan for local development. No payment is collected.",
                    duration_days=30,
                    price=Decimal("0.00"),
                    max_entries=None,
                    is_active=True,
                )
            )

        trainer = db.scalar(select(User).where(User.email == "demo-trainer@example.invalid"))
        if trainer is None:
            trainer = User(
                email="demo-trainer@example.invalid",
                password_hash=hash_password("disabled-demo-account"),
                first_name="Alex",
                last_name="Trainer",
                role=UserRole.trainer,
                is_active=False,
            )
            db.add(trainer)
            db.flush()

        class_type = db.scalar(select(ClassType).where(ClassType.name == "Demo movement"))
        if class_type is None:
            class_type = ClassType(
                name="Demo movement",
                description=(
                    "Example class used to preview Calendar. "
                    "Replace it with your own schedule."
                ),
                duration_minutes=45,
                default_capacity=12,
            )
            db.add(class_type)
            db.flush()

        today = date.today()
        for offset in range(14):
            class_day = today + timedelta(days=offset)
            if class_day.weekday() not in {0, 2, 4, 5}:
                continue
            start_at = datetime.combine(class_day, time(18, 0), tzinfo=UTC)
            exists = db.scalar(
                select(ClassSession.id).where(
                    ClassSession.class_type_id == class_type.id,
                    ClassSession.starts_at == start_at,
                )
            )
            if exists is None:
                db.add(
                    ClassSession(
                        class_type_id=class_type.id,
                        trainer_id=trainer.id,
                        starts_at=start_at,
                        ends_at=start_at + timedelta(minutes=45),
                        capacity=12,
                        room="Studio A",
                    )
                )
        db.commit()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed-demo", action="store_true", help="add sample plan and classes")
    args = parser.parse_args()
    Base.metadata.create_all(bind=engine)
    if args.seed_demo:
        seed_demo_content()
    print("GymFlow database is ready.")


if __name__ == "__main__":
    main()
