import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_hex
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema, DropSchema

from alembic import command
from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app
from app.models.user import User
from app.services.memberships import activate_coach_membership
from tests.test_postgresql_integration import _is_same_database

GROUPS = "/api/v1/groups"


@dataclass
class GroupTestHarness:
    client: TestClient
    sessions: sessionmaker[Session]
    password: str = field(repr=False)

    def auth(self, user: User) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(user.id)}"}

    def new_user(self, coach: bool = False) -> User:
        with self.sessions.begin() as db:
            user = User(
                email=f"group-test-{uuid4().hex}@example.com",
                password_hash="fixture-placeholder",
                first_name="Group",
                last_name="Tester",
            )
            db.add(user)
        if coach:
            self.renew(user)
        return user

    def renew(self, user: User) -> None:
        now = datetime.now(UTC)
        with self.sessions() as db:
            activate_coach_membership(
                db,
                user_id=user.id,
                starts_at=now - timedelta(hours=1),
                expires_at=now + timedelta(days=1),
            )

    def create(self, owner: User, format: str = "group") -> dict:
        response = self.client.post(
            GROUPS,
            headers=self.auth(owner),
            json={"name": "Training", "format": format, "password": self.password},
        )
        assert response.status_code == 201, response.json()
        return response.json()

    def join(self, member: User, group_code: str) -> Response:
        return self.client.post(
            f"{GROUPS}/{group_code}/join",
            headers=self.auth(member),
            json={"password": self.password},
        )

    def invite(self, owner: User, group_code: str, member: User) -> dict:
        response = self.client.post(
            f"{GROUPS}/{group_code}/invites",
            headers=self.auth(owner),
            json={"user_code": member.public_code},
        )
        assert response.status_code == 201, response.json()
        return response.json()


@pytest.fixture
def groups_api(monkeypatch: pytest.MonkeyPatch) -> Iterator[GroupTestHarness]:
    test_url = os.getenv("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to a disposable local PostgreSQL database.")
    url = make_url(test_url)
    if (
        url.get_backend_name() != "postgresql"
        or url.host not in ("localhost", "127.0.0.1", "::1")
        or {"host", "hostaddr", "service"}.intersection(url.query)
        or not url.database
        or _is_same_database(test_url)
    ):
        pytest.fail("Coaching group tests require a separate loopback PostgreSQL database.")

    schema = f"groups_test_{uuid4().hex}"
    scoped_url = url.update_query_dict({"options": f"-csearch_path={schema} -cTimeZone=UTC"})
    base_engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    engine = create_engine(scoped_url, poolclass=NullPool, hide_parameters=True)
    schema_created = False
    try:
        with base_engine.begin() as connection:
            server = connection.execute(
                text("SELECT host(inet_server_addr()), current_database()")
            ).one()
            assert server[0] in ("127.0.0.1", "::1") and server[1] == url.database
            connection.execute(CreateSchema(schema))
        schema_created = True
        monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)
        monkeypatch.setattr(
            settings, "database_url_unpooled", scoped_url.render_as_string(hide_password=False)
        )
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        command.upgrade(config, "head")

        sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        def override_db() -> Iterator[Session]:
            with sessions() as db:
                yield db

        monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
        monkeypatch.setattr(settings, "jwt_secret_key", SecretStr(token_hex(32)))
        with TestClient(app) as client:
            yield GroupTestHarness(client, sessions, token_hex(12))
    finally:
        engine.dispose()
        if schema_created:
            with base_engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        base_engine.dispose()
