"""Add per-user idempotency keys to payments.

Revision ID: 20261128_0002
Revises: 20261128_0001
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261128_0002"
down_revision: str | Sequence[str] | None = "20261128_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("idempotency_key", sa.Uuid(), nullable=True))
    op.create_index(
        "uq_payments_user_id_idempotency_key",
        "payments",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    """Remove replay keys and their index while retaining payment history."""
    op.drop_index("uq_payments_user_id_idempotency_key", table_name="payments")
    op.drop_column("payments", "idempotency_key")
