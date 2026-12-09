"""Add immutable public codes to users.

Revision ID: 20261209_0001
Revises: 20261206_0001
"""

import sqlalchemy as sa

from alembic import op

revision = "20261209_0001"
down_revision = "20261206_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("public_code", sa.String(36)))
    op.create_unique_constraint("uq_users_public_code", "users", ["public_code"])
    op.alter_column(
        "users",
        "public_code",
        server_default=sa.text("'usr_' || replace(gen_random_uuid()::text, '-', '')"),
    )
    op.execute("""
        DO $$
        BEGIN
            FOR attempt IN 1..3 LOOP
                BEGIN
                    UPDATE users SET public_code = DEFAULT;
                    RETURN;
                EXCEPTION WHEN unique_violation THEN
                    IF attempt = 3 THEN
                        RAISE;
                    END IF;
                END;
            END LOOP;
        END;
        $$;
    """)
    op.alter_column("users", "public_code", nullable=False)
    op.create_check_constraint(
        "ck_users_public_code_format", "users", "public_code ~ '^usr_[0-9a-f]{32}$'"
    )
    op.execute("""
        CREATE FUNCTION reject_public_code_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Public codes are immutable' USING ERRCODE = '23514';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER users_public_code_immutable
        BEFORE UPDATE OF public_code ON users
        FOR EACH ROW WHEN (OLD.public_code IS DISTINCT FROM NEW.public_code)
        EXECUTE FUNCTION reject_public_code_change()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER users_public_code_immutable ON users")
    op.execute("DROP FUNCTION reject_public_code_change()")
    op.drop_column("users", "public_code")
