"""Store independently scheduled workout program assignments.

Revision ID: 20261210_0002
Revises: 20261210_0001
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261210_0002"
down_revision = "20261210_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "program_assignments",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("assigned_by_user_id", sa.BigInteger(), nullable=False),
        sa.Column("personal_user_id", sa.BigInteger(), nullable=True),
        sa.Column("group_id", sa.BigInteger(), nullable=True),
        sa.Column("source_program_id", sa.BigInteger(), nullable=False),
        sa.Column("source_version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("cycle_days", sa.Integer(), nullable=False),
        sa.Column("snapshot_items", JSONB(), nullable=False),
        sa.Column("anchor_date", sa.Date(), nullable=False),
        sa.Column("time_zone", sa.String(255), nullable=False),
        sa.Column("status", sa.String(6), nullable=False, server_default="active"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("schedule_epoch", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "activated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("generation_not_before", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"],
            ["users.id"],
            name="program_assignments_assigned_by_user_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["personal_user_id"],
            ["users.id"],
            name="program_assignments_personal_user_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["coaching_groups.id"],
            name="program_assignments_group_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_program_id"],
            ["workout_programs.id"],
            name="program_assignments_source_program_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(personal_user_id IS NULL) <> (group_id IS NULL)",
            name="ck_program_assignments_one_target",
        ),
        sa.CheckConstraint(
            "personal_user_id IS NULL OR personal_user_id = assigned_by_user_id",
            name="ck_program_assignments_personal_assigner",
        ),
        sa.CheckConstraint(
            "cycle_days BETWEEN 1 AND 366", name="ck_program_assignments_cycle_days"
        ),
        sa.CheckConstraint(
            "version >= 1 AND source_version >= 1 AND schedule_epoch >= 1",
            name="ck_program_assignments_versions",
        ),
        sa.CheckConstraint(
            "CASE WHEN jsonb_typeof(snapshot_items) = 'array' "
            "THEN jsonb_array_length(snapshot_items) BETWEEN 1 AND 128 ELSE false END",
            name="ck_program_assignments_snapshot_items",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'ended') "
            "AND (status = 'paused') = (paused_at IS NOT NULL) "
            "AND (status = 'ended') = (ended_at IS NOT NULL)",
            name="ck_program_assignments_lifecycle",
        ),
    )
    op.create_index(
        "uq_program_assignments_ongoing_personal",
        "program_assignments",
        ["personal_user_id", "source_program_id"],
        unique=True,
        postgresql_where=sa.text("personal_user_id IS NOT NULL AND status <> 'ended'"),
    )
    op.create_index(
        "uq_program_assignments_ongoing_group",
        "program_assignments",
        ["group_id", "source_program_id"],
        unique=True,
        postgresql_where=sa.text("group_id IS NOT NULL AND status <> 'ended'"),
    )
    op.create_index(
        "ix_program_assignments_personal_id",
        "program_assignments",
        ["personal_user_id", "id"],
    )
    op.create_index("ix_program_assignments_group_id", "program_assignments", ["group_id", "id"])
    op.create_index(
        "ix_program_assignments_active_id",
        "program_assignments",
        ["id"],
        postgresql_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    op.drop_table("program_assignments")
