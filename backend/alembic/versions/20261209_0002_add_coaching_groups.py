"""Add coaching groups and membership intervals.

Revision ID: 20261209_0002
Revises: 20261209_0001
"""

import sqlalchemy as sa

from alembic import op

revision = "20261209_0002"
down_revision = "20261209_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "coaching_groups",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "public_code",
            sa.String(36),
            nullable=False,
            server_default=sa.text("'grp_' || replace(gen_random_uuid()::text, '-', '')"),
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("format", sa.String(10), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("public_code", name="uq_coaching_groups_public_code"),
        sa.CheckConstraint("public_code ~ '^grp_[0-9a-f]{32}$'", name="ck_coaching_groups_code"),
        sa.CheckConstraint("format IN ('individual', 'group')", name="ck_coaching_groups_format"),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name="coaching_groups_owner_id_fkey", ondelete="RESTRICT"
        ),
    )
    op.create_index(
        "ix_coaching_groups_discovery_owner_id",
        "coaching_groups",
        ["owner_id", "id"],
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.create_table(
        "group_memberships",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("group_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "joined_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("left_at", sa.DateTime(timezone=True)),
        sa.Column("is_manager", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint("left_at >= joined_at", name="ck_group_memberships_interval"),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["coaching_groups.id"],
            name="group_memberships_group_id_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="group_memberships_user_id_fkey", ondelete="RESTRICT"
        ),
    )
    op.create_index(
        "uq_group_memberships_active_group_user",
        "group_memberships",
        ["group_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("left_at IS NULL"),
    )
    op.create_index(
        "ix_group_memberships_active_user_group",
        "group_memberships",
        ["user_id", "group_id"],
        postgresql_where=sa.text("left_at IS NULL"),
    )
    op.execute("""
        CREATE TRIGGER coaching_groups_public_code_immutable
        BEFORE UPDATE OF public_code ON coaching_groups
        FOR EACH ROW WHEN (OLD.public_code IS DISTINCT FROM NEW.public_code)
        EXECUTE FUNCTION reject_public_code_change()
    """)
    op.execute("""
        CREATE FUNCTION reject_group_format_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Group formats are immutable' USING ERRCODE = '23514';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER coaching_groups_format_immutable
        BEFORE UPDATE OF format ON coaching_groups
        FOR EACH ROW WHEN (OLD.format IS DISTINCT FROM NEW.format)
        EXECUTE FUNCTION reject_group_format_change()
    """)


def downgrade() -> None:
    op.drop_table("group_memberships")
    op.drop_table("coaching_groups")
    op.execute("DROP FUNCTION reject_group_format_change()")
