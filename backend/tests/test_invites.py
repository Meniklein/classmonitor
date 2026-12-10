from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_db_session, get_redis
from app.core.invites import hash_invite_code
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    AuditLog,
    Base,
    CuratorAssignment,
    Department,
    Group,
    GroupMembership,
    Invite,
    StarostaAssignment,
    User,
    UserRole,
)

PASSWORD = "password123"


class FakeRedis:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def setex(self, key: str, _ttl: int, value: str) -> None:
        self._data[key] = value

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def delete(self, key: str) -> None:
        self._data.pop(key, None)


def _seed(session: Session) -> dict:
    dept = Department(name="Информационные технологии", code="IT")
    group = Group(name="Ф-202", department=dept, schedule_name="Ф-202")
    other = Group(name="М-101", department=dept, schedule_name="М-101")
    session.add_all([dept, group, other])
    session.commit()
    owner = User(
        username="owner",
        email="owner@example.test",
        full_name="Колягин Владелец",
        password_hash=hash_password(PASSWORD),
        role=UserRole.OWNER,
    )
    session.add(owner)
    session.commit()
    return {"group": group.id, "other": other.id, "owner": owner.id}


@pytest.fixture()
def setup() -> Iterator[tuple[TestClient, dict, Session]]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    data = _seed(session)
    fake = FakeRedis()

    def _override_db() -> Iterator[Session]:
        yield session

    app = create_app()
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: fake
    client = TestClient(app)
    try:
        yield client, data, session
    finally:
        session.close()


def _login(client: TestClient, login: str) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"login": login, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def _create_invite(client: TestClient, headers: dict[str, str], **overrides) -> dict:
    payload = {
        "role": "curator",
        "group_id": str(overrides.pop("group_id")),
        "last_name": "Кураторова",
        "first_name": "Ольга",
        "email": "curator.new@example.test",
    }
    payload.update(overrides)
    response = client.post("/api/invites", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _register(client: TestClient, code: str, **overrides):
    payload = {
        "code": code,
        "username": "new.curator",
        "email": "curator.new@example.test",
        "password": PASSWORD,
    }
    payload.update(overrides)
    return client.post("/api/auth/register", json=payload)


def test_full_invite_chain_owner_curator_starosta_student(setup) -> None:
    client, data, session = setup
    owner_headers = _login(client, "owner")
    curator_invite = _create_invite(client, owner_headers, group_id=data["group"])
    assert curator_invite["status"] == "active"
    assert curator_invite["code"].startswith("CM-")
    assert curator_invite["role"] == "curator"
    registered = _register(client, curator_invite["code"])
    assert registered.status_code == 201, registered.text
    curator = registered.json()["user"]
    assert curator["role"] == "curator"
    assert curator["username"] == "new.curator"
    assert curator["effective_role"] == "curator"
    assert curator["primary_group_id"] == str(data["group"])
    assert session.query(CuratorAssignment).filter_by(revoked_at=None).count() == 1
    again = _register(
        client, curator_invite["code"], username="second.curator", email="second@example.test"
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "invite_used"
    curator_headers = {"X-CSRF-Token": registered.json()["csrf_token"]}
    starosta_invite = _create_invite(
        client, curator_headers, group_id=data["group"], role="starosta",
        last_name="Старостин", first_name="Пётр", email=None,
    )
    starosta = _register(
        client, starosta_invite["code"], username="starosta.petr", email="starosta@example.test"
    )
    assert starosta.status_code == 201, starosta.text
    assert starosta.json()["user"]["effective_role"] == "starosta"
    assert starosta.json()["user"]["is_starosta"] is True
    assignment = session.query(StarostaAssignment).filter_by(revoked_at=None).one()
    assert assignment.can_mark_attendance is True
    assert assignment.can_manage_grades is False
    starosta_headers = {"X-CSRF-Token": starosta.json()["csrf_token"]}
    student_invite = _create_invite(
        client, starosta_headers, group_id=data["group"], role="student",
        last_name="Студентов", first_name="Иван", email=None,
    )
    student = _register(
        client, student_invite["code"], username="student.ivan", email="student@example.test"
    )
    assert student.status_code == 201, student.text
    assert student.json()["user"]["role"] == "student"
    profile_id = student.json()["user"]["student_profile_id"]
    assert profile_id is not None
    membership = (
        session.query(GroupMembership)
        .filter_by(student_profile_id=uuid.UUID(profile_id))
        .one()
    )
    assert membership.group_id == data["group"]
    actions = {log.action for log in session.query(AuditLog).all()}
    assert {"invite.created", "invite.used", "user.registered"} <= actions


def test_invite_chain_is_enforced_by_server(setup) -> None:
    client, data, session = setup
    owner_headers = _login(client, "owner")
    curator_invite = _create_invite(client, owner_headers, group_id=data["group"])
    registered = _register(client, curator_invite["code"])
    curator_headers = {"X-CSRF-Token": registered.json()["csrf_token"]}
    response = client.post(
        "/api/invites",
        json={
            "role": "curator", "group_id": str(data["group"]),
            "last_name": "Ещё", "first_name": "Куратор", "email": "another@example.test",
        },
        headers=curator_headers,
    )
    assert response.status_code == 403
    response = client.post(
        "/api/invites",
        json={
            "role": "starosta", "group_id": str(data["other"]),
            "last_name": "Старостин", "first_name": "Пётр",
        },
        headers=curator_headers,
    )
    assert response.status_code == 403
    session.add(
        User(
            username="plain.student",
            email="plain@example.test",
            full_name="Простой Студент",
            password_hash=hash_password(PASSWORD),
            role=UserRole.STUDENT,
        )
    )
    session.commit()
    plain_headers = _login(client, "plain.student")
    response = client.post(
        "/api/invites",
        json={
            "role": "student", "group_id": str(data["group"]),
            "last_name": "Второй", "first_name": "Студент",
        },
        headers=plain_headers,
    )
    assert response.status_code == 403
    assert client.post("/api/auth/logout", headers=plain_headers).status_code == 200
    assert client.get("/api/invites").status_code == 401


def test_invite_errors_are_explicit(setup) -> None:
    client, data, session = setup
    owner_headers = _login(client, "owner")
    missing = _register(client, "CM-XXXX-XXXX-XXXX")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "invite_not_found"
    expired_invite = _create_invite(
        client, owner_headers, group_id=data["group"], email="expired@example.test"
    )
    row = session.query(Invite).filter_by(code_hash=hash_invite_code(expired_invite["code"])).one()
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    session.commit()
    expired = _register(
        client, expired_invite["code"], username="expired", email="expired@example.test"
    )
    assert expired.status_code == 410
    assert expired.json()["error"]["code"] == "invite_expired"
    revoked_invite = _create_invite(
        client, owner_headers, group_id=data["group"], email="revoked@example.test"
    )
    revoke = client.post(f"/api/invites/{revoked_invite['id']}/revoke", headers=owner_headers)
    assert revoke.status_code == 200
    assert revoke.json()["status"] == "revoked"
    revoked = _register(
        client, revoked_invite["code"], username="revoked", email="revoked@example.test"
    )
    assert revoked.status_code == 409
    assert revoked.json()["error"]["code"] == "invite_revoked"
    listed = client.get("/api/invites", headers=owner_headers).json()
    statuses = {item["status"] for item in listed}
    assert {"expired", "revoked"} <= statuses
    assert all("code" not in item for item in listed)


def test_registration_rejects_foreign_email_and_duplicates(setup) -> None:
    client, data, session = setup
    owner_headers = _login(client, "owner")
    invite = _create_invite(client, owner_headers, group_id=data["group"])
    mismatch = _register(client, invite["code"], email="other@example.test")
    assert mismatch.status_code == 400
    assert mismatch.json()["error"]["code"] == "invite_email_mismatch"
    assert _register(client, invite["code"]).status_code == 201
    owner_headers = _login(client, "owner")
    second_invite = _create_invite(
        client, owner_headers, group_id=data["group"],
        email="second.curator@example.test", last_name="Второй", first_name="Куратор",
    )
    duplicate_login = _register(
        client, second_invite["code"], email="second.curator@example.test"
    )
    assert duplicate_login.status_code == 409
    assert duplicate_login.json()["error"]["code"] == "conflict"
    stored = session.query(Invite.code_hash).all()
    assert all(len(row[0]) == 64 for row in stored)


def test_login_by_username_and_by_legacy_email(setup) -> None:
    client, _data, session = setup
    session.add(
        User(
            email="legacy@example.test", full_name="Старый Аккаунт",
            password_hash=hash_password(PASSWORD), role=UserRole.CURATOR,
        )
    )
    session.commit()
    assert _login(client, "owner")
    assert _login(client, "owner@example.test")
    assert _login(client, "legacy@example.test")
    assert client.post(
        "/api/auth/login", json={"login": "owner", "password": "wrong"}
    ).status_code == 401


def test_invite_attempts_are_rate_limited(setup) -> None:
    client, _data, _session = setup
    seen = set()
    for index in range(12):
        response = _register(
            client, f"CM-AAAA-AAAA-{index:04d}",
            username=f"user{index}", email=f"user{index}@example.test",
        )
        seen.add(response.status_code)
        if response.status_code == 429:
            assert response.json()["error"]["code"] == "rate_limited"
            break
    assert 429 in seen



