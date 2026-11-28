"""Configure Coach Membership pricing and plan currencies.

Revision ID: 20261128_0001
Revises: 20261120_0001
Create Date: 2026-11-28
"""

from collections.abc import Sequence
from decimal import Decimal

import sqlalchemy as sa

from alembic import op

revision: str = "20261128_0001"
down_revision: str | Sequence[str] | None = "20261120_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

membership_types = sa.table(
    "membership_types",
    sa.column("code", sa.String(50)),
    sa.column("currency", sa.String(3)),
    sa.column("price", sa.Numeric(10, 2)),
    sa.column("duration_days", sa.Integer()),
)


def upgrade() -> None:
    op.add_column("membership_types", sa.Column("currency", sa.String(3), nullable=True))
    op.execute(membership_types.update().values(currency="PLN"))
    op.execute(
        membership_types.update()
        .where(membership_types.c.code == "coach")
        .values(price=Decimal("3.00"), currency="USD", duration_days=30)
    )
    op.alter_column("membership_types", "currency", existing_type=sa.String(3), nullable=False)


def downgrade() -> None:
    """Restore the seeded Coach price and duration to NULL and drop all plan currencies."""
    op.execute(
        membership_types.update()
        .where(membership_types.c.code == "coach")
        .values(price=None, duration_days=None)
    )
    op.drop_column("membership_types", "currency")
