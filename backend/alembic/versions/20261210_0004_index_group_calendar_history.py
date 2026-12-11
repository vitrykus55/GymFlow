"""Index membership intervals used for group calendar visibility.

Revision ID: 20261210_0004
Revises: 20261210_0003
"""

from alembic import op

revision = "20261210_0004"
down_revision = "20261210_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_group_memberships_user_group_joined_at",
        "group_memberships",
        ["user_id", "group_id", "joined_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_group_memberships_user_group_joined_at", table_name="group_memberships")
