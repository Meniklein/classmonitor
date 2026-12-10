from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_db_session, get_redis
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    Base,
    CuratorAssignment,
    Department,
    DepartmentHeadAssignment,
    Group,
    GroupMembership,
    StarostaAssignment,
    StudentProfile,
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


def _user(email: str, name: str, role: UserRole, profile=None, blocked=False) -> User:
    return User(
        email=email,
        full_name=name,
        password_hash=hash_password(PASSWORD),
        role=role,
        student_profile_id=profile.id if profile is not None else None,
        is_blocked=blocked,
    )


def _seed(session: Session) -> dict:
    dept1 = Department(name="Информационные технологии", code="IT")
    dept2 = Department(name="Математика", code="MATH")
    group1 = Group(name="Ф-202", department=dept1)
    group2 = Group(name="М-101", department=dept2)
    p1 = StudentProfile(last_name="Лапин", first_name="Михаил")
    p2 = StudentProfile(last_name="Петрова", first_name="Анна")
    p3 = StudentProfile(last_name="Сидоров", first_name="Иван")
    session.add_all([dept1, dept2, group1, group2, p1, p2, p3])
    session.commit()
    session.add_all(
        [
            GroupMembership(group_id=group1.id, student_profile_id=p1.id),
            GroupMembership(group_id=group2.id, student_profile_id=p2.id),
            GroupMembership(group_id=group1.id, student_profile_id=p3.id),
        ]
    )
    owner = _user("owner@example.test", "Владелец", UserRole.OWNER)
    head = _user("head@example.test", "Заведующий", UserRole.DEPARTMENT_HEAD)
    curator = _user("curator@example.test", "Куратор", UserRole.CURATOR)
    s1 = _user("s1@example.test", "Студент 1", UserRole.STUDENT, p1)
    s2 = _user("s2@example.test", "Студент 2", UserRole.STUDENT, p2)
    s3 = _user("s3@example.test", "Студент 3", UserRole.STUDENT, p3)
    blocked = _user("blocked@example.test", "Заблокированный", UserRole.CURATOR, blocked=True)
    session.add_all([owner, head, curator, s1, s2, s3, blocked])
    session.commit()
    session.add_all(
        [
            DepartmentHeadAssignment(department_id=dept1.id, user_id=head.id),
            CuratorAssignment(group_id=group1.id, user_id=curator.id),
            StarostaAssignment(
                group_id=group1.id,
                student_profile_id=p1.id,
                can_mark_attendance=True,
                can_mark_excused=True,
                can_manage_grades=False,
            ),
        ]
    )
    session.commit()
    return {
        "group1": group1.id,
        "group2": group2.id,
        "p1": p1.id,
        "p2": p2.id,
        "p3": p3.id,
    }


@pytest.fixture()
def setup() -> Iterator[tuple[TestClient, dict]]:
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
        yield client, data
    finally:
        session.close()


def _login(client: TestClient, email: str, **extra) -> TestClient:
    body = {"email": email, "password": PASSWORD, **extra}
    response = client.post("/api/auth/login", json=body)
    assert response.status_code == 200, response.text
    return client


def test_login_and_me_owner(setup) -> None:
    client, _data = setup
    response = client.post(
        "/api/auth/login", json={"email": "owner@example.test", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "owner"
    assert response.json()["csrf_token"]
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "owner@example.test"


def test_login_wrong_password_and_unknown_are_both_401(setup) -> None:
    client, _data = setup
    for email in ("owner@example.test", "nobody@example.test"):
        response = client.post(
            "/api/auth/login", json={"email": email, "password": "wrong-password"}
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "invalid_credentials"


def test_blocked_user_cannot_login(setup) -> None:
    client, _data = setup
    response = client.post(
        "/api/auth/login", json={"email": "blocked@example.test", "password": PASSWORD}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "account_blocked"


def test_me_without_auth_is_401(setup) -> None:
    client, _data = setup
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/groups/00000000-0000-0000-0000-000000000000").status_code == 401


def test_logout_requires_csrf_and_invalidates_session(setup) -> None:
    client, _data = setup
    login = client.post(
        "/api/auth/login", json={"email": "owner@example.test", "password": PASSWORD}
    )
    csrf = login.json()["csrf_token"]
    assert client.post("/api/auth/logout").status_code == 403
    response = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_owner_can_access_all_groups_and_profiles(setup) -> None:
    client, data = setup
    _login(client, "owner@example.test")
    for key in ("group1", "group2"):
        assert client.get(f"/api/groups/{data[key]}").status_code == 200
    for key in ("p1", "p2", "p3"):
        assert client.get(f"/api/students/{data[key]}").status_code == 200


def test_curator_only_own_group(setup) -> None:
    client, data = setup
    _login(client, "curator@example.test")
    assert client.get(f"/api/groups/{data['group1']}").status_code == 200
    assert client.get(f"/api/groups/{data['group2']}").status_code == 403
    assert client.get(f"/api/students/{data['p1']}").status_code == 200
    assert client.get(f"/api/students/{data['p2']}").status_code == 403


def test_head_only_own_department(setup) -> None:
    client, data = setup
    _login(client, "head@example.test")
    assert client.get(f"/api/groups/{data['group1']}").status_code == 200
    assert client.get(f"/api/groups/{data['group2']}").status_code == 403
    assert client.get(f"/api/students/{data['p1']}").status_code == 200
    assert client.get(f"/api/students/{data['p2']}").status_code == 403


def test_student_only_own_profile_and_group(setup) -> None:
    client, data = setup
    _login(client, "s3@example.test")
    assert client.get(f"/api/students/{data['p3']}").status_code == 200
    assert client.get(f"/api/students/{data['p1']}").status_code == 403
    assert client.get(f"/api/groups/{data['group1']}").status_code == 200
    assert client.get(f"/api/groups/{data['group2']}").status_code == 403


def test_starosta_can_access_groupmate_profile_but_plain_student_cannot(setup) -> None:
    client, data = setup
    _login(client, "s1@example.test")
    me = client.get("/api/auth/me").json()
    assert me["is_starosta"] is True
    assert me["starosta_permissions"]["can_mark_attendance"] is True
    assert me["starosta_permissions"]["can_manage_grades"] is False
    assert client.get(f"/api/students/{data['p3']}").status_code == 200
    assert client.get(f"/api/students/{data['p2']}").status_code == 403


def test_role_cannot_be_escalated_via_login_payload(setup) -> None:
    client, _data = setup
    _login(client, "s3@example.test", role="owner")
    assert client.get("/api/auth/me").json()["role"] == "student"