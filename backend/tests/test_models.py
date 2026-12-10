import pytest
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    inspect,
)
from sqlalchemy.dialects.postgresql import ENUM, dialect
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex

from app.db.base import Base
from app.models import (
    AuthRefreshToken,
    Booking,
    CheckIn,
    ClassSession,
    ClassType,
    CoachingGroup,
    GroupInvite,
    GroupMembership,
    GroupMessage,
    Membership,
    MembershipType,
    Payment,
    PlannedWorkout,
    ProgramAssignment,
    ProgramOccurrence,
    User,
    WorkoutProgram,
    WorkoutProgramItem,
)


def _constraint_names(table_name: str, constraint_type: type[object]) -> set[str]:
    table = Base.metadata.tables[table_name]
    return {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, constraint_type) and constraint.name is not None
    }


def test_all_model_mappers_configure_successfully() -> None:
    configure_mappers()

    assert {mapper.class_ for mapper in Base.registry.mappers} == {
        User,
        AuthRefreshToken,
        MembershipType,
        Membership,
        Payment,
        ClassType,
        ClassSession,
        Booking,
        CheckIn,
        PlannedWorkout,
        ProgramAssignment,
        ProgramOccurrence,
        CoachingGroup,
        GroupMembership,
        GroupMessage,
        GroupInvite,
        WorkoutProgram,
        WorkoutProgramItem,
    }


def test_expected_tables_and_primary_keys_are_registered() -> None:
    expected_tables = {
        "users",
        "auth_refresh_tokens",
        "membership_types",
        "memberships",
        "payments",
        "class_types",
        "class_sessions",
        "bookings",
        "check_ins",
        "planned_workouts",
        "coaching_groups",
        "group_memberships",
        "group_messages",
        "group_invites",
        "workout_programs",
        "workout_program_items",
        "program_assignments",
        "program_occurrences",
    }

    assert set(Base.metadata.tables) == expected_tables
    for table_name in expected_tables:
        assert list(Base.metadata.tables[table_name].primary_key.columns.keys()) == ["id"]
        assert isinstance(Base.metadata.tables[table_name].c.id.type, BigInteger)


@pytest.mark.parametrize(
    ("table_name", "column_name", "column_type", "nullable", "length"),
    [
        ("users", "email", String, False, 255),
        ("users", "phone", String, True, 30),
        ("users", "birth_date", Date, True, None),
        ("users", "is_active", Boolean, False, None),
        ("auth_refresh_tokens", "token_hash", String, False, 64),
        ("auth_refresh_tokens", "expires_at", DateTime, False, None),
        ("auth_refresh_tokens", "revoked_at", DateTime, True, None),
        ("auth_refresh_tokens", "replaced_by_token_id", BigInteger, True, None),
        ("class_types", "duration_minutes", Integer, False, None),
        ("class_sessions", "room", String, True, 50),
        ("class_sessions", "capacity", Integer, False, None),
        ("membership_types", "duration_days", Integer, True, None),
        ("membership_types", "max_entries", Integer, True, None),
        ("memberships", "starts_at", DateTime, False, None),
        ("memberships", "expires_at", DateTime, False, None),
        ("payments", "currency", String, False, 3),
        ("check_ins", "membership_id", BigInteger, True, None),
        ("planned_workouts", "created_by_user_id", BigInteger, False, None),
        ("planned_workouts", "title", String, False, 120),
        ("planned_workouts", "description", Text, True, None),
        ("planned_workouts", "occurrence_id", BigInteger, True, None),
    ],
)
def test_important_columns_preserve_types_and_nullability(
    table_name: str,
    column_name: str,
    column_type: type[object],
    nullable: bool,
    length: int | None,
) -> None:
    column = Base.metadata.tables[table_name].c[column_name]

    assert isinstance(column.type, column_type)
    assert column.nullable is nullable
    if length is not None:
        assert column.type.length == length


def test_numeric_columns_preserve_precision_and_scale() -> None:
    membership_price = Base.metadata.tables["membership_types"].c.price
    payment_amount = Base.metadata.tables["payments"].c.amount

    for column in (membership_price, payment_amount):
        assert isinstance(column.type, Numeric)
        assert (column.type.precision, column.type.scale) == (10, 2)
    assert membership_price.nullable is True
    assert payment_amount.nullable is False


def test_timestamp_columns_are_timezone_aware() -> None:
    timestamp_columns = (
        ("users", "created_at"),
        ("users", "updated_at"),
        ("auth_refresh_tokens", "expires_at"),
        ("auth_refresh_tokens", "revoked_at"),
        ("auth_refresh_tokens", "created_at"),
        ("class_sessions", "starts_at"),
        ("class_sessions", "ends_at"),
        ("bookings", "created_at"),
        ("bookings", "cancelled_at"),
        ("check_ins", "checked_in_at"),
        ("check_ins", "checked_out_at"),
        ("payments", "paid_at"),
        ("membership_types", "created_at"),
        ("membership_types", "updated_at"),
        ("memberships", "starts_at"),
        ("memberships", "expires_at"),
        ("memberships", "created_at"),
        ("memberships", "updated_at"),
        ("planned_workouts", "starts_at"),
        ("planned_workouts", "ends_at"),
        ("planned_workouts", "created_at"),
        ("planned_workouts", "updated_at"),
        ("program_assignments", "activated_at"),
        ("program_assignments", "generation_not_before"),
        ("program_assignments", "updated_at"),
        ("program_assignments", "paused_at"),
        ("program_assignments", "ended_at"),
        ("program_occurrences", "nominal_starts_at"),
        ("program_occurrences", "nominal_ends_at"),
        ("program_occurrences", "created_at"),
        ("program_occurrences", "updated_at"),
    )

    for table_name, column_name in timestamp_columns:
        column = Base.metadata.tables[table_name].c[column_name]
        assert isinstance(column.type, DateTime)
        assert column.type.timezone is True


@pytest.mark.parametrize(
    ("table_name", "column_name", "enum_name", "values"),
    [
        ("users", "role", "user_role", ["client", "coach"]),
        (
            "memberships",
            "status",
            "membership_status",
            ["pending", "active", "expired", "cancelled"],
        ),
        ("payments", "status", "payment_status", ["pending", "paid", "failed", "refunded"]),
        ("payments", "method", "payment_method", ["card", "cash", "transfer", "simulated"]),
        (
            "bookings",
            "status",
            "booking_status",
            ["confirmed", "waitlist", "cancelled", "attended", "no_show"],
        ),
        ("check_ins", "method", "checkin_method", ["qr", "manual", "card"]),
    ],
)
def test_postgresql_enums_preserve_names_and_values(
    table_name: str, column_name: str, enum_name: str, values: list[str]
) -> None:
    enum_type = Base.metadata.tables[table_name].c[column_name].type

    assert isinstance(enum_type, ENUM)
    assert enum_type.name == enum_name
    assert enum_type.enums == values
    assert enum_type.create_type is False


@pytest.mark.parametrize(
    ("source_model", "relationship_name", "target_model", "back_populates"),
    [
        (User, "bookings", Booking, "user"),
        (User, "memberships", Membership, "user"),
        (User, "payments", Payment, "user"),
        (User, "check_ins", CheckIn, "user"),
        (User, "refresh_tokens", AuthRefreshToken, "user"),
        (AuthRefreshToken, "user", User, "refresh_tokens"),
        (User, "class_sessions_as_trainer", ClassSession, "trainer"),
        (ClassType, "class_sessions", ClassSession, "class_type"),
        (ClassSession, "class_type", ClassType, "class_sessions"),
        (ClassSession, "trainer", User, "class_sessions_as_trainer"),
        (ClassSession, "bookings", Booking, "class_session"),
        (Booking, "class_session", ClassSession, "bookings"),
        (Booking, "user", User, "bookings"),
        (MembershipType, "memberships", Membership, "membership_type"),
        (Membership, "user", User, "memberships"),
        (Membership, "membership_type", MembershipType, "memberships"),
        (Membership, "payments", Payment, "membership"),
        (Membership, "check_ins", CheckIn, "membership"),
        (Payment, "user", User, "payments"),
        (Payment, "membership", Membership, "payments"),
        (CheckIn, "user", User, "check_ins"),
        (CheckIn, "membership", Membership, "check_ins"),
        (PlannedWorkout, "occurrence", ProgramOccurrence, None),
    ],
)
def test_relationships_have_expected_back_populates(
    source_model: type[object],
    relationship_name: str,
    target_model: type[object],
    back_populates: str | None,
) -> None:
    relationship = inspect(source_model).relationships[relationship_name]

    assert relationship.mapper.class_ is target_model
    assert relationship.back_populates == back_populates


def test_foreign_keys_reference_expected_columns_and_on_delete_actions() -> None:
    expected_foreign_keys = {
        "program_assignments_assigned_by_user_id_fkey": (
            "program_assignments",
            "assigned_by_user_id",
            "users.id",
            "RESTRICT",
        ),
        "program_assignments_personal_user_id_fkey": (
            "program_assignments",
            "personal_user_id",
            "users.id",
            "RESTRICT",
        ),
        "program_assignments_group_id_fkey": (
            "program_assignments",
            "group_id",
            "coaching_groups.id",
            "RESTRICT",
        ),
        "program_assignments_source_program_id_fkey": (
            "program_assignments",
            "source_program_id",
            "workout_programs.id",
            "RESTRICT",
        ),
        "workout_programs_owner_id_fkey": ("workout_programs", "owner_id", "users.id", "RESTRICT"),
        "workout_program_items_program_id_fkey": (
            "workout_program_items",
            "program_id",
            "workout_programs.id",
            "CASCADE",
        ),
        "group_invites_group_id_fkey": (
            "group_invites",
            "group_id",
            "coaching_groups.id",
            "CASCADE",
        ),
        "group_invites_sender_id_fkey": ("group_invites", "sender_id", "users.id", "RESTRICT"),
        "group_invites_recipient_id_fkey": (
            "group_invites",
            "recipient_id",
            "users.id",
            "RESTRICT",
        ),
        "bookings_session_id_fkey": ("bookings", "session_id", "class_sessions.id", "CASCADE"),
        "bookings_user_id_fkey": ("bookings", "user_id", "users.id", "CASCADE"),
        "check_ins_membership_id_fkey": (
            "check_ins",
            "membership_id",
            "memberships.id",
            "SET NULL",
        ),
        "check_ins_user_id_fkey": ("check_ins", "user_id", "users.id", "CASCADE"),
        "auth_refresh_tokens_user_id_fkey": (
            "auth_refresh_tokens",
            "user_id",
            "users.id",
            "CASCADE",
        ),
        "auth_refresh_tokens_replaced_by_token_id_fkey": (
            "auth_refresh_tokens",
            "replaced_by_token_id",
            "auth_refresh_tokens.id",
            "SET NULL",
        ),
        "class_sessions_class_type_id_fkey": (
            "class_sessions",
            "class_type_id",
            "class_types.id",
            None,
        ),
        "class_sessions_trainer_id_fkey": ("class_sessions", "trainer_id", "users.id", None),
        "memberships_membership_type_id_fkey": (
            "memberships",
            "membership_type_id",
            "membership_types.id",
            None,
        ),
        "memberships_user_id_fkey": ("memberships", "user_id", "users.id", "CASCADE"),
        "payments_membership_id_fkey": ("payments", "membership_id", "memberships.id", "SET NULL"),
        "payments_user_id_fkey": ("payments", "user_id", "users.id", None),
        "planned_workouts_created_by_user_id_fkey": (
            "planned_workouts",
            "created_by_user_id",
            "users.id",
            "CASCADE",
        ),
        "planned_workouts_occurrence_id_fkey": (
            "planned_workouts",
            "occurrence_id",
            "program_occurrences.id",
            "CASCADE",
        ),
        "program_occurrences_assignment_id_fkey": (
            "program_occurrences",
            "assignment_id",
            "program_assignments.id",
            "CASCADE",
        ),
        "coaching_groups_owner_id_fkey": ("coaching_groups", "owner_id", "users.id", "RESTRICT"),
        "group_memberships_group_id_fkey": (
            "group_memberships",
            "group_id",
            "coaching_groups.id",
            "CASCADE",
        ),
        "group_memberships_user_id_fkey": (
            "group_memberships",
            "user_id",
            "users.id",
            "RESTRICT",
        ),
        "group_messages_group_id_fkey": (
            "group_messages",
            "group_id",
            "coaching_groups.id",
            "CASCADE",
        ),
        "group_messages_author_id_fkey": (
            "group_messages",
            "author_id",
            "users.id",
            "RESTRICT",
        ),
    }

    actual_foreign_keys = {
        foreign_key.constraint.name: (
            foreign_key.parent.table.name,
            foreign_key.parent.name,
            foreign_key.target_fullname,
            foreign_key.ondelete,
        )
        for table in Base.metadata.tables.values()
        for foreign_key in table.foreign_keys
    }

    assert actual_foreign_keys == expected_foreign_keys


@pytest.mark.parametrize(
    ("table_name", "expected_constraints", "constraint_type"),
    [
        ("users", {"uq_users_public_code"}, UniqueConstraint),
        ("users", {"ck_users_public_code_format"}, CheckConstraint),
        ("bookings", {"ux_booking_session_user"}, UniqueConstraint),
        ("class_types", {"class_types_name_key"}, UniqueConstraint),
        (
            "membership_types",
            {"membership_types_name_key", "uq_membership_types_code"},
            UniqueConstraint,
        ),
        ("check_ins", {"ck_checkout_after_checkin"}, CheckConstraint),
        ("class_sessions", {"ck_session_capacity", "ck_session_time"}, CheckConstraint),
        (
            "class_types",
            {"ck_class_types_capacity", "ck_class_types_duration"},
            CheckConstraint,
        ),
        (
            "membership_types",
            {
                "ck_membership_types_duration",
                "ck_membership_types_entries",
                "ck_membership_types_price",
            },
            CheckConstraint,
        ),
        ("memberships", {"ck_membership_timestamps"}, CheckConstraint),
        ("payments", {"ck_payments_amount"}, CheckConstraint),
        ("auth_refresh_tokens", {"uq_auth_refresh_tokens_token_hash"}, UniqueConstraint),
        ("planned_workouts", {"ck_planned_workouts_interval"}, CheckConstraint),
        ("planned_workouts", {"uq_planned_workouts_occurrence_id"}, UniqueConstraint),
        ("program_occurrences", {"uq_program_occurrences_identity"}, UniqueConstraint),
        (
            "program_occurrences",
            {
                "ck_program_occurrences_identity_bounds",
                "ck_program_occurrences_nominal_interval",
                "ck_program_occurrences_state",
            },
            CheckConstraint,
        ),
        ("group_messages", {"ck_group_messages_body_length"}, CheckConstraint),
        (
            "program_assignments",
            {
                "ck_program_assignments_one_target",
                "ck_program_assignments_personal_assigner",
                "ck_program_assignments_cycle_days",
                "ck_program_assignments_versions",
                "ck_program_assignments_snapshot_items",
                "ck_program_assignments_lifecycle",
            },
            CheckConstraint,
        ),
    ],
)
def test_named_constraints_are_registered(
    table_name: str, expected_constraints: set[str], constraint_type: type[object]
) -> None:
    assert expected_constraints <= _constraint_names(table_name, constraint_type)


def test_important_indexes_and_functional_email_index_are_registered() -> None:
    expected_indexes = {
        "group_invites": {
            "uq_group_invites_pending_group_recipient",
            "ix_group_invites_group_id",
            "ix_group_invites_recipient_id",
        },
        "bookings": {"ix_bookings_session", "ix_bookings_user_id"},
        "check_ins": {"ix_check_ins_checked_in_at", "ix_check_ins_user_time"},
        "class_sessions": {"ix_class_sessions_starts_at", "ix_class_sessions_trainer"},
        "memberships": {
            "ix_memberships_status_expires",
            "ix_memberships_user_id",
            "uq_memberships_active_user_type",
        },
        "payments": {
            "ix_payments_paid_at",
            "ix_payments_user_id",
            "uq_payments_user_id_idempotency_key",
        },
        "planned_workouts": {
            "ix_planned_workouts_creator_starts_at",
            "ix_planned_workouts_generated_starts_at",
        },
        "program_occurrences": {"ix_program_occurrences_assignment_state_nominal_date"},
        "program_assignments": {
            "ix_program_assignments_personal_id",
            "ix_program_assignments_group_id",
            "ix_program_assignments_active_id",
            "uq_program_assignments_ongoing_personal",
            "uq_program_assignments_ongoing_group",
        },
        "coaching_groups": {"ix_coaching_groups_discovery_owner_id"},
        "group_memberships": {
            "ix_group_memberships_active_user_group",
            "ix_group_memberships_user_group_joined_at",
            "uq_group_memberships_active_group_user",
        },
        "group_messages": {"ix_group_messages_group_id_id"},
        "users": {"ix_users_role", "ux_users_email_lower"},
        "auth_refresh_tokens": {
            "ix_auth_refresh_tokens_expires_at",
            "ix_auth_refresh_tokens_family_id",
            "ix_auth_refresh_tokens_user_id",
        },
    }

    for table_name, expected_names in expected_indexes.items():
        actual_names = {index.name for index in Base.metadata.tables[table_name].indexes}
        assert actual_names == expected_names

    email_index = next(
        index
        for index in Base.metadata.tables["users"].indexes
        if index.name == "ux_users_email_lower"
    )
    email_index_ddl = str(CreateIndex(email_index).compile(dialect=dialect()))

    assert email_index.unique is True
    assert "lower((email)::text)" in email_index_ddl
