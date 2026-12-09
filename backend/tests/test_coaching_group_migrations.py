import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema, DropSchema

from alembic import command
from app.core import security
from app.core.config import settings
from app.db.session import get_db
from app.main import app
from tests.test_calendar import local_postgres_url as local_postgres_url

pytestmark = pytest.mark.integration
FEATURE_BASE = "20261206_0001"
PUBLIC_CODES_REVISION = "20261209_0001"
FEATURE_HEAD = "20261209_0004"
FEATURE_TABLES = {"coaching_groups", "group_memberships", "group_invites", "group_messages"}
USER_CODE_PATTERN = r"usr_[0-9a-f]{32}"
GROUP_CODE_PATTERN = r"grp_[0-9a-f]{32}"


@pytest.fixture
def isolated_schema(
    local_postgres_url: URL, monkeypatch: pytest.MonkeyPatch, pytestconfig: pytest.Config
) -> Iterator[tuple[Config, Engine]]:
    schema = f"coaching_migration_{uuid4().hex}"
    url = local_postgres_url.update_query_dict(
        {"options": f"-csearch_path={schema} -cTimeZone=UTC"}
    )
    database = create_engine(local_postgres_url, poolclass=NullPool, hide_parameters=True)
    isolated = create_engine(url, poolclass=NullPool, hide_parameters=True)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)
    monkeypatch.setattr(
        settings, "database_url_unpooled", url.render_as_string(hide_password=False)
    )
    config = Config(str(pytestconfig.rootpath / "alembic.ini"))
    try:
        with database.begin() as connection:
            connection.execute(CreateSchema(schema))
        with isolated.connect() as connection:
            address, name, actual_schema = connection.execute(
                text("SELECT host(inet_server_addr()), current_database(), current_schema()")
            ).one()
            assert address in {"127.0.0.1", "::1"}
            assert (name, actual_schema) == (local_postgres_url.database, schema)
        yield config, isolated
    finally:
        isolated.dispose()
        with database.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        database.dispose()


@dataclass(frozen=True)
class LegacyRows:
    owner_id: int
    other_id: int
    workout_id: int
    membership_id: int
    payment_id: int
    payment_key: UUID


def _insert_legacy_rows(engine: Engine, password: str) -> LegacyRows:
    password_hash = security.hash_password(password)
    now = datetime.now(UTC)
    payment_key = uuid4()
    with engine.begin() as connection:
        owner_id = connection.execute(
            text("""
                INSERT INTO users (email, password_hash, first_name, last_name, role)
                VALUES ('coach@example.com', :hash, 'Legacy', 'Coach', 'coach') RETURNING id
            """),
            {"hash": password_hash},
        ).scalar_one()
        other_id = connection.execute(
            text("""
                INSERT INTO users (email, password_hash, first_name, last_name)
                VALUES ('client@example.com', :hash, 'Legacy', 'Client') RETURNING id
            """),
            {"hash": password_hash},
        ).scalar_one()
        workout_id = connection.execute(
            text("""
                INSERT INTO planned_workouts (created_by_user_id, title, starts_at, ends_at)
                VALUES (:user, 'Migration workout', :start, :end) RETURNING id
            """),
            {"user": owner_id, "start": now, "end": now + timedelta(hours=1)},
        ).scalar_one()
        membership_id = connection.execute(
            text("""
                INSERT INTO memberships (user_id, membership_type_id, starts_at, expires_at)
                VALUES (:user, (SELECT id FROM membership_types WHERE code = 'coach'), :start, :end)
                RETURNING id
            """),
            {"user": owner_id, "start": now - timedelta(days=1), "end": now + timedelta(days=1)},
        ).scalar_one()
        payment_id = connection.execute(
            text("""
                INSERT INTO payments (user_id, membership_id, amount, idempotency_key, status)
                VALUES (:user, :membership, 3, :key, 'paid') RETURNING id
            """),
            {"user": owner_id, "membership": membership_id, "key": payment_key},
        ).scalar_one()
    return LegacyRows(owner_id, other_id, workout_id, membership_id, payment_id, payment_key)


def _assert_legacy_rows(engine: Engine, rows: LegacyRows) -> None:
    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT id, role FROM users WHERE id IN (:owner, :other) ORDER BY id"),
            {"owner": rows.owner_id, "other": rows.other_id},
        ).all() == [(rows.owner_id, "coach"), (rows.other_id, "client")]
        assert connection.execute(
            text("SELECT created_by_user_id, title FROM planned_workouts WHERE id = :id"),
            {"id": rows.workout_id},
        ).one() == (rows.owner_id, "Migration workout")
        assert connection.execute(
            text("SELECT user_id, status FROM memberships WHERE id = :id"),
            {"id": rows.membership_id},
        ).one() == (rows.owner_id, "active")
        assert connection.execute(
            text(
                "SELECT user_id, membership_id, idempotency_key, status FROM payments WHERE id=:id"
            ),
            {"id": rows.payment_id},
        ).one() == (rows.owner_id, rows.membership_id, rows.payment_key, "paid")


def _user_codes(engine: Engine) -> dict[int, str]:
    with engine.connect() as connection:
        return dict(connection.execute(text("SELECT id, public_code FROM users")).all())


def _assert_profiles(client: TestClient, token: str, user_id: int, code: str) -> None:
    assert security.decode_access_token(token)["sub"] == str(user_id)
    for path in ("/api/v1/auth/me", "/api/v1/users/me"):
        response = client.get(path, headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        assert response.json()["id"] == user_id
        assert response.json()["public_code"] == code


def _login(client: TestClient, email: str, password: str) -> str:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_coaching_upgrade_preserves_legacy_data_and_numeric_auth_subject(
    isolated_schema: tuple[Config, Engine], monkeypatch: pytest.MonkeyPatch
) -> None:
    config, engine = isolated_schema
    monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(token_hex(32)))

    def isolated_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, isolated_session)
    command.upgrade(config, FEATURE_BASE)
    password = token_hex(18)
    existing = _insert_legacy_rows(engine, password)
    old_token = security.create_access_token(existing.owner_id)
    prefeature_tables = set(inspect(engine).get_table_names())

    command.upgrade(config, PUBLIC_CODES_REVISION)
    codes = _user_codes(engine)
    assert codes.keys() == {existing.owner_id, existing.other_id}
    assert len(set(codes.values())) == 2
    assert all(re.fullmatch(USER_CODE_PATTERN, code) for code in codes.values())
    command.upgrade(config, FEATURE_HEAD)
    assert set(inspect(engine).get_table_names()) == prefeature_tables | FEATURE_TABLES
    assert _user_codes(engine) == codes
    _assert_legacy_rows(engine, existing)

    with TestClient(app) as client:
        owner_code = codes[existing.owner_id]
        _assert_profiles(client, old_token, existing.owner_id, owner_code)
        login_token = _login(client, "coach@example.com", password)
        _assert_profiles(client, login_token, existing.owner_id, owner_code)
        retry_code = f"usr_{uuid4().hex}"
        candidates = iter((owner_code, retry_code))
        monkeypatch.setattr("app.services.auth.new_user_code", lambda: next(candidates))
        registration = client.post(
            "/api/v1/auth/register",
            json={
                "email": "new-client@example.com",
                "password": password,
                "first_name": "New",
                "last_name": "Client",
            },
        )
        assert registration.status_code == 201
        new_id = registration.json()["id"]
        new_code = _user_codes(engine)[new_id]
        assert new_id not in codes
        assert new_code == retry_code
        assert re.fullmatch(USER_CODE_PATTERN, new_code)
        new_token = _login(client, "new-client@example.com", password)
        _assert_profiles(client, new_token, new_id, new_code)

    command.downgrade(config, FEATURE_BASE)
    assert set(inspect(engine).get_table_names()) == prefeature_tables
    assert "public_code" not in {column["name"] for column in inspect(engine).get_columns("users")}
    _assert_legacy_rows(engine, existing)
    command.upgrade(config, FEATURE_HEAD)
    assert _user_codes(engine).keys() == {existing.owner_id, existing.other_id, new_id}
    assert len(set(_user_codes(engine).values())) == 3
    _assert_legacy_rows(engine, existing)


def _assert_db_rejects(
    engine: Engine,
    sql: str,
    parameters: dict[str, int | str],
    sqlstate: str,
    constraint: str | None,
) -> None:
    with pytest.raises(IntegrityError) as failure, engine.begin() as connection:
        connection.execute(text(sql), parameters)
    assert failure.value.orig.sqlstate == sqlstate
    if constraint is not None:
        assert failure.value.orig.diag.constraint_name == constraint


def test_coaching_fresh_upgrade_enforces_storage_constraints_and_round_trips(
    isolated_schema: tuple[Config, Engine],
) -> None:
    config, engine = isolated_schema
    assert inspect(engine).get_table_names() == []
    command.upgrade(config, FEATURE_HEAD)
    database = inspect(engine)
    head_tables = set(database.get_table_names())
    assert FEATURE_TABLES <= head_tables
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == FEATURE_HEAD
    legacy = _insert_legacy_rows(engine, token_hex(18))
    with engine.begin() as connection:
        group, code = connection.execute(
            text("""
                INSERT INTO coaching_groups (owner_id, name, format, password_hash)
                VALUES (:owner, 'Migration group', 'group', :hash) RETURNING id, public_code
            """),
            {"owner": legacy.owner_id, "hash": security.hash_password(token_hex(18))},
        ).one()
        connection.execute(
            text("INSERT INTO group_memberships (group_id, user_id) VALUES (:group, :user)"),
            {"group": group, "user": legacy.owner_id},
        )

        connection.execute(
            text("""
                INSERT INTO group_invites
                    (group_id, sender_id, recipient_id, created_at, expires_at)
                VALUES (:group, :sender, :recipient, now(), now() + INTERVAL '7 days')
            """),
            {"group": group, "sender": legacy.owner_id, "recipient": legacy.other_id},
        )
        connection.execute(
            text("""
                INSERT INTO group_messages (group_id, author_id, body)
                VALUES (:group, :author, 'Migration message')
            """),
            {"group": group, "author": legacy.owner_id},
        )

    assert re.fullmatch(GROUP_CODE_PATTERN, code)
    users = _user_codes(engine)
    _assert_db_rejects(
        engine,
        "UPDATE users SET public_code = :code WHERE id = :id",
        {"id": legacy.owner_id, "code": f"usr_{uuid4().hex}"},
        "23514",
        None,
    )
    _assert_db_rejects(
        engine,
        """
        INSERT INTO users (email, first_name, last_name, password_hash, public_code)
        SELECT 'third@example.com', first_name, last_name, password_hash, public_code
        FROM users WHERE id = :id
        """,
        {"id": legacy.owner_id},
        "23505",
        "uq_users_public_code",
    )
    _assert_db_rejects(
        engine,
        "UPDATE coaching_groups SET public_code = :code WHERE id = :id",
        {"id": group, "code": f"grp_{uuid4().hex}"},
        "23514",
        None,
    )
    _assert_db_rejects(
        engine,
        "UPDATE coaching_groups SET format = 'individual' WHERE id = :id",
        {"id": group},
        "23514",
        None,
    )
    _assert_db_rejects(
        engine,
        """
        INSERT INTO coaching_groups (owner_id, name, format, password_hash, public_code)
        SELECT owner_id, name, format, password_hash, public_code FROM coaching_groups WHERE id=:id
        """,
        {"id": group},
        "23505",
        "uq_coaching_groups_public_code",
    )
    _assert_db_rejects(
        engine,
        "INSERT INTO group_memberships (group_id, user_id) VALUES (:group, :user)",
        {"group": group, "user": legacy.owner_id},
        "23505",
        "uq_group_memberships_active_group_user",
    )
    _assert_db_rejects(
        engine,
        "UPDATE group_memberships SET left_at = joined_at - INTERVAL '1 sec' WHERE group_id=:group",
        {"group": group},
        "23514",
        "ck_group_memberships_interval",
    )

    _assert_db_rejects(
        engine,
        """
        INSERT INTO group_invites (group_id, sender_id, recipient_id, created_at, expires_at)
        SELECT group_id, sender_id, recipient_id, created_at, expires_at
        FROM group_invites WHERE group_id = :group
        """,
        {"group": group},
        "23505",
        "uq_group_invites_pending_group_recipient",
    )
    _assert_db_rejects(
        engine,
        "UPDATE group_invites SET state = 'accepted' WHERE group_id = :group",
        {"group": group},
        "23514",
        "ck_group_invites_resolution",
    )

    _assert_db_rejects(
        engine,
        "UPDATE group_messages SET body = '' WHERE group_id = :group",
        {"group": group},
        "23514",
        "ck_group_messages_body_length",
    )

    command.downgrade(config, PUBLIC_CODES_REVISION)
    assert FEATURE_TABLES.isdisjoint(inspect(engine).get_table_names())
    assert _user_codes(engine) == users
    command.downgrade(config, FEATURE_BASE)
    assert "public_code" not in {column["name"] for column in inspect(engine).get_columns("users")}
    _assert_legacy_rows(engine, legacy)
    command.upgrade(config, FEATURE_HEAD)
    assert set(inspect(engine).get_table_names()) == head_tables
    assert _user_codes(engine).keys() == users.keys()
    with engine.connect() as connection:
        for table in sorted(FEATURE_TABLES):
            assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 0
