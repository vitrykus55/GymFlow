from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.public_codes import is_unique_violation
from app.models.user import User
from app.schemas.users import UpdateUserProfileRequest
from app.services.auth import EMAIL_UNIQUE_CONSTRAINT, EmailAlreadyRegisteredError


def update_user_profile(
    db: Session,
    user: User,
    profile_update: UpdateUserProfileRequest,
) -> User:
    """Apply an authenticated user's explicitly supplied profile fields."""
    updates = profile_update.model_dump(exclude_unset=True)
    email = updates.get("email")
    if email is not None:
        existing_user_id = db.scalar(
            select(User.id).where(func.lower(User.email) == email, User.id != user.id)
        )
        if existing_user_id is not None:
            raise EmailAlreadyRegisteredError

    for field_name, value in updates.items():
        setattr(user, field_name, value)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if is_unique_violation(exc, EMAIL_UNIQUE_CONSTRAINT):
            raise EmailAlreadyRegisteredError from exc
        raise

    db.refresh(user)
    return user
