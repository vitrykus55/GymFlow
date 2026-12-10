"""Store reusable workout programs.

Revision ID: 20261210_0001
Revises: 20261209_0004
"""

import sqlalchemy as sa

from alembic import op

revision = "20261210_0001"
down_revision = "20261209_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workout_programs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("public_code", sa.String(36), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("cycle_days", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name="workout_programs_owner_id_fkey", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("public_code", name="uq_workout_programs_public_code"),
        sa.CheckConstraint(
            "public_code ~ '^prg_[0-9a-f]{32}$'", name="ck_workout_programs_public_code"
        ),
        sa.CheckConstraint("cycle_days BETWEEN 1 AND 366", name="ck_workout_programs_cycle_days"),
        sa.CheckConstraint("version >= 1", name="ck_workout_programs_version"),
    )
    op.create_index("ix_workout_programs_owner_id_id", "workout_programs", ["owner_id", "id"])
    op.create_table(
        "workout_program_items",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("program_id", sa.BigInteger(), nullable=False),
        sa.Column("item_key", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("day", sa.Integer(), nullable=False),
        sa.Column("local_start", sa.Time(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("description", sa.Text()),
        sa.ForeignKeyConstraint(
            ["program_id"],
            ["workout_programs.id"],
            name="workout_program_items_program_id_fkey",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("item_key", name="uq_workout_program_items_item_key"),
        sa.CheckConstraint("day BETWEEN 1 AND 366", name="ck_workout_program_items_day"),
        sa.CheckConstraint(
            "duration_minutes BETWEEN 1 AND 1440", name="ck_workout_program_items_duration"
        ),
        sa.CheckConstraint("position BETWEEN 0 AND 127", name="ck_workout_program_items_position"),
    )
    op.create_index(
        "ix_workout_program_items_program_position",
        "workout_program_items",
        ["program_id", "position"],
    )


def downgrade() -> None:
    op.drop_table("workout_program_items")
    op.drop_table("workout_programs")
