"""Promote an already registered user to administrator from a trusted terminal."""

import sys

from sqlalchemy import func, select

from app.db.models import User, UserRole
from app.db.session import SessionLocal


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m app.db.promote_admin <email>")
    email = sys.argv[1].strip().lower()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(func.lower(User.email) == email))
        if user is None:
            raise SystemExit("No account found. Register the account before promoting it.")
        user.role = UserRole.admin
        db.commit()
    print(f"Administrator role granted to {email}.")


if __name__ == "__main__":
    main()
