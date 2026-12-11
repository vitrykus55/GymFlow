"""Store generated workout provenance and repeating occurrence identities.

Revision ID: 20261210_0003
Revises: 20261210_0002
"""

import sqlalchemy as sa

from alembic import op

revision = "20261210_0003"
down_revision = "20261210_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "program_occurrences",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("assignment_id", sa.BigInteger(), nullable=False),
        sa.Column("schedule_epoch", sa.Integer(), nullable=False),
        sa.Column("item_key", sa.Uuid(), nullable=False),
        sa.Column("cycle_index", sa.Integer(), nullable=False),
        sa.Column("nominal_date", sa.Date(), nullable=False),
        sa.Column("nominal_starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("nominal_ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(9), server_default="scheduled", nullable=False),
        sa.Column("time_overridden", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("title_overridden", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "description_overridden", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["assignment_id"],
            ["program_assignments.id"],
            name="program_occurrences_assignment_id_fkey",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "assignment_id",
            "schedule_epoch",
            "item_key",
            "cycle_index",
            name="uq_program_occurrences_identity",
        ),
        sa.CheckConstraint(
            "schedule_epoch >= 1 AND cycle_index >= 0",
            name="ck_program_occurrences_identity_bounds",
        ),
        sa.CheckConstraint(
            "nominal_ends_at > nominal_starts_at", name="ck_program_occurrences_nominal_interval"
        ),
        sa.CheckConstraint(
            "state IN ('scheduled', 'hidden', 'skipped', 'retired')",
            name="ck_program_occurrences_state",
        ),
    )
    op.create_index(
        "ix_program_occurrences_assignment_state_nominal_date",
        "program_occurrences",
        ["assignment_id", "state", "nominal_date"],
    )
    op.add_column("planned_workouts", sa.Column("occurrence_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "planned_workouts_occurrence_id_fkey",
        "planned_workouts",
        "program_occurrences",
        ["occurrence_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_planned_workouts_occurrence_id", "planned_workouts", ["occurrence_id"]
    )
    op.create_index(
        "ix_planned_workouts_generated_starts_at",
        "planned_workouts",
        ["starts_at"],
        postgresql_where=sa.text("occurrence_id IS NOT NULL"),
    )


def downgrade() -> None:
    # Older applications treat all workout rows as personal, using creator attribution.
    op.execute("DELETE FROM planned_workouts WHERE occurrence_id IS NOT NULL")
    op.drop_index("ix_planned_workouts_generated_starts_at", table_name="planned_workouts")
    op.drop_constraint("uq_planned_workouts_occurrence_id", "planned_workouts", type_="unique")
    op.drop_constraint(
        "planned_workouts_occurrence_id_fkey", "planned_workouts", type_="foreignkey"
    )
    op.drop_column("planned_workouts", "occurrence_id")
    op.drop_table("program_occurrences")
