"""Add targeted coaching group invitations.

Revision ID: 20261209_0003
Revises: 20261209_0002
"""

import sqlalchemy as sa

from alembic import op

revision = "20261209_0003"
down_revision = "20261209_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "group_invites",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("group_id", sa.BigInteger(), nullable=False),
        sa.Column("sender_id", sa.BigInteger(), nullable=False),
        sa.Column("recipient_id", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("state", sa.String(8), server_default=sa.text("'pending'"), nullable=False),
        sa.CheckConstraint(
            "state IN ('pending', 'accepted', 'declined', 'revoked', 'expired')",
            name="ck_group_invites_state",
        ),
        sa.CheckConstraint(
            "expires_at > created_at AND (resolved_at IS NULL OR resolved_at >= created_at)",
            name="ck_group_invites_timestamps",
        ),
        sa.CheckConstraint(
            "(state = 'pending') = (resolved_at IS NULL)", name="ck_group_invites_resolution"
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["coaching_groups.id"],
            name="group_invites_group_id_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["sender_id"], ["users.id"], name="group_invites_sender_id_fkey", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["recipient_id"],
            ["users.id"],
            name="group_invites_recipient_id_fkey",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "uq_group_invites_pending_group_recipient",
        "group_invites",
        ["group_id", "recipient_id"],
        unique=True,
        postgresql_where=sa.text("state = 'pending'"),
    )
    op.create_index("ix_group_invites_group_id", "group_invites", ["group_id", "id"])
    op.create_index("ix_group_invites_recipient_id", "group_invites", ["recipient_id", "id"])


def downgrade() -> None:
    op.drop_table("group_invites")
