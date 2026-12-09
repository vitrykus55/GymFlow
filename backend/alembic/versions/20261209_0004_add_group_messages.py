"""Store messages for coaching groups.

Revision ID: 20261209_0004
Revises: 20261209_0003
"""

import sqlalchemy as sa

from alembic import op

revision = "20261209_0004"
down_revision = "20261209_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "group_messages",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("group_id", sa.BigInteger(), nullable=False),
        sa.Column("author_id", sa.BigInteger(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "char_length(body) BETWEEN 1 AND 4000", name="ck_group_messages_body_length"
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["coaching_groups.id"],
            name="group_messages_group_id_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["users.id"],
            name="group_messages_author_id_fkey",
            ondelete="RESTRICT",
        ),
    )
    op.create_index("ix_group_messages_group_id_id", "group_messages", ["group_id", "id"])


def downgrade() -> None:
    op.drop_table("group_messages")
