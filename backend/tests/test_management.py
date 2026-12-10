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
    AuditLog,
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


def _user(email: str, name: str, role: UserRole, profile=None) -> User:
    return User(
        email=email,
        full_name=name,
        password_hash=hash_password(PASSWORD),
        role=role,
        student_profile_id=profile.id if profile is not None else None,
    )


def _seed(session: Session) -> dict:
    dept1 = Department(name="Информационные технологии", code="IT")
    dept2 = Department(name="Математика", code="MATH")
    group1 = Group(name="Ф-202", department=dept1)
    group2 = Group(name="М-101", department=dept2)
    p1 = StudentProfile(last_name="Лапин", first_name="Михаил")
    p2 = StudentProfile(last_name="Сидоров", first_name="Иван")
    p3 = StudentProfile(last_name="Петрова", first_name="Анна")
    session.add_all([dept1, dept2, group1, group2, p1, p2, p3])
    session.commit()
    session.add_all(
        [
            GroupMembership(group_id=group1.id, student_profile_id=p1.id),
            GroupMembership(group_id=group1.id, student_profile_id=p2.id),
            GroupMembership(group_id=group2.id, student_profile_id=p3.id),
        ]
    )
    owner = _user("owner@example.test", "Владелец", UserRole.OWNER)
    head = _user("head@example.test", "Заведующий", UserRole.DEPARTMENT_HEAD)
    curator = _user("curator@example.test", "Куратор", UserRole.CURATOR)
    curator2 = _user("curator2@example.test", "Куратор 2", UserRole.CURATOR)
    s1 = _user("s1@example.test", "Студент 1", UserRole.STUDENT, p1)
    session.add_all([owner, head, curator, curator2, s1])
    session.commit()
    session.add_all(
        [
            DepartmentHeadAssignment(department_id=dept1.id, user_id=head.id),
            CuratorAssignment(group_id=group1.id, user_id=curator.id),
        ]
    )
    session.commit()
    return {
        "dept1": dept1.id,
        "dept2": dept2.id,
        "group1": group1.id,
        "group2": group2.id,
        "p1": p1.id,
        "p2": p2.id,
        "p3": p3.id,
        "owner": owner.id,
        "curator": curator.id,
        "curator2": curator2.id,
    }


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


def _login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def _actions(session: Session) -> list[str]:
    return [log.action for log in session.query(AuditLog).all()]


def test_owner_acceptance_path_writes_audit(setup) -> None:
    client, _data, session = setup
    headers = _login(client, "owner@example.test")
    dept = client.post(
        "/api/departments", json={"name": "Экономика", "code": "ECO"}, headers=headers
    )
    assert dept.status_code == 200, dept.text
    group = client.post(
        "/api/groups",
        json={"department_id": dept.json()["id"], "name": "Э-301", "schedule_name": "Э-301"},
        headers=headers,
    )
    assert group.status_code == 200, group.text
    group_id = group.json()["id"]
    assert group.json()["schedule_name"] == "Э-301"
    user = client.post(
        "/api/users",
        json={
            "email": "New.Curator@example.test",
            "full_name": "Новый куратор",
            "password": PASSWORD,
            "role": "curator",
        },
        headers=headers,
    )
    assert user.status_code == 200, user.text
    assert user.json()["email"] == "new.curator@example.test"
    assign = client.post(
        f"/api/groups/{group_id}/curator", json={"user_id": user.json()["id"]}, headers=headers
    )
    assert assign.status_code == 200, assign.text
    updated = client.patch(
        f"/api/groups/{group_id}", json={"schedule_name": "Э-301а"}, headers=headers
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["schedule_name"] == "Э-301а"
    assert updated.json()["curator_user_id"] == user.json()["id"]
    listed = {item["name"] for item in client.get("/api/groups").json()}
    assert {"Ф-202", "М-101", "Э-301"} <= listed
    actions = set(_actions(session))
    assert {
        "department.created",
        "group.created",
        "user.created",
        "curator.assigned",
        "group.updated",
    } <= actions


def test_mutations_require_csrf(setup) -> None:
    client, data, _session = setup
    _login(client, "owner@example.test")
    response = client.post("/api/departments", json={"name": "Экономика", "code": "ECO"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_invalid"
    response = client.post(
        f"/api/groups/{data['group1']}/members",
        json={"last_name": "Новиков", "first_name": "Пётр"},
    )
    assert response.status_code == 403


def test_management_requires_auth(setup) -> None:
    client, _data, _session = setup
    assert client.get("/api/groups").status_code == 401
    assert client.get("/api/users").status_code == 401


def test_curator_cannot_use_owner_endpoints(setup) -> None:
    client, data, _session = setup
    headers = _login(client, "curator@example.test")
    assert client.get("/api/users").status_code == 403
    response = client.post(
        "/api/groups",
        json={"department_id": str(data["dept1"]), "name": "Ф-303"},
        headers=headers,
    )
    assert response.status_code == 403
    response = client.post(
        "/api/users",
        json={
            "email": "x@example.test",
            "full_name": "Икс",
            "password": PASSWORD,
            "role": "owner",
        },
        headers=headers,
    )
    assert response.status_code == 403
    response = client.post(
        f"/api/groups/{data['group1']}/curator",
        json={"user_id": str(data["curator"])},
        headers=headers,
    )
    assert response.status_code == 403


def test_curator_adds_students_only_to_own_groups(setup) -> None:
    client, data, session = setup
    headers = _login(client, "curator@example.test")
    created = client.post(
        f"/api/groups/{data['group1']}/members",
        json={"last_name": "Новиков", "first_name": "Пётр"},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    assert created.json()["full_name"] == "Новиков Пётр"
    assert created.json()["has_account"] is False
    members = client.get(f"/api/groups/{data['group1']}/members")
    assert members.status_code == 200
    assert len(members.json()) == 3
    foreign = client.post(
        f"/api/groups/{data['group2']}/members",
        json={"last_name": "Чужой", "first_name": "Студент"},
        headers=headers,
    )
    assert foreign.status_code == 403
    assert client.get(f"/api/groups/{data['group2']}/members").status_code == 403
    duplicate = client.post(
        f"/api/groups/{data['group1']}/members",
        json={"student_profile_id": str(data["p1"])},
        headers=headers,
    )
    assert duplicate.status_code == 409
    incomplete = client.post(
        f"/api/groups/{data['group1']}/members", json={"last_name": "Безымянный"}, headers=headers
    )
    assert incomplete.status_code == 400
    assert "group_membership.created" in _actions(session)


def test_starosta_must_be_group_member(setup) -> None:
    client, data, _session = setup
    headers = _login(client, "curator@example.test")
    response = client.post(
        f"/api/groups/{data['group1']}/starosta",
        json={"student_profile_id": str(data["p3"])},
        headers=headers,
    )
    assert response.status_code == 400
    foreign = client.post(
        f"/api/groups/{data['group2']}/starosta",
        json={"student_profile_id": str(data["p3"])},
        headers=headers,
    )
    assert foreign.status_code == 403


def test_reassigning_starosta_revokes_previous_permissions(setup) -> None:
    client, data, session = setup
    headers = _login(client, "curator@example.test")
    first = client.post(
        f"/api/groups/{data['group1']}/starosta",
        json={"student_profile_id": str(data["p1"]), "can_mark_attendance": True},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["can_mark_attendance"] is True
    assert first.json()["can_manage_grades"] is False
    second = client.post(
        f"/api/groups/{data['group1']}/starosta",
        json={"student_profile_id": str(data["p2"]), "can_manage_grades": True},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    active = session.query(StarostaAssignment).filter_by(revoked_at=None).all()
    assert len(active) == 1
    assert active[0].student_profile_id == data["p2"]
    old = session.query(StarostaAssignment).filter_by(student_profile_id=data["p1"]).one()
    assert old.revoked_at is not None
    actions = _actions(session)
    assert actions.count("starosta.assigned") == 2
    assert actions.count("starosta.revoked") == 1
    _login(client, "s1@example.test")
    me = client.get("/api/auth/me").json()
    assert me["is_starosta"] is False
    assert me["starosta_permissions"] is None


def test_starosta_permissions_update_and_revoke(setup) -> None:
    client, data, session = setup
    headers = _login(client, "curator@example.test")
    url = f"/api/groups/{data['group1']}/starosta"
    permissions = {
        "can_mark_attendance": True,
        "can_mark_excused": False,
        "can_manage_grades": True,
    }
    assert client.patch(url, json=permissions, headers=headers).status_code == 404
    assigned = client.post(url, json={"student_profile_id": str(data["p1"])}, headers=headers)
    assert assigned.status_code == 200, assigned.text
    updated = client.patch(url, json=permissions, headers=headers)
    assert updated.status_code == 200, updated.text
    assert updated.json()["can_mark_attendance"] is True
    assert updated.json()["can_mark_excused"] is False
    assert updated.json()["can_manage_grades"] is True
    log = session.query(AuditLog).filter_by(action="starosta.permissions_updated").one()
    assert log.old_values == {
        "can_mark_attendance": False,
        "can_mark_excused": False,
        "can_manage_grades": False,
    }
    assert log.new_values == permissions
    assert client.post(f"{url}/revoke", headers=headers).status_code == 200
    assert session.query(StarostaAssignment).filter_by(revoked_at=None).count() == 0
    assert client.post(f"{url}/revoke", headers=headers).status_code == 404


def test_removing_member_revokes_starosta(setup) -> None:
    client, data, session = setup
    headers = _login(client, "curator@example.test")
    assigned = client.post(
        f"/api/groups/{data['group1']}/starosta",
        json={"student_profile_id": str(data["p1"])},
        headers=headers,
    )
    assert assigned.status_code == 200, assigned.text
    removed = client.post(
        f"/api/groups/{data['group1']}/members/{data['p1']}/remove", headers=headers
    )
    assert removed.status_code == 200, removed.text
    assert session.query(StarostaAssignment).filter_by(revoked_at=None).count() == 0
    members = client.get(f"/api/groups/{data['group1']}/members").json()
    assert [item["student_profile_id"] for item in members] == [str(data["p2"])]
    actions = _actions(session)
    assert "group_membership.ended" in actions
    assert "starosta.revoked" in actions


def test_reassigning_curator_revokes_previous_access(setup) -> None:
    client, data, session = setup
    headers = _login(client, "owner@example.test")
    response = client.post(
        f"/api/groups/{data['group1']}/curator",
        json={"user_id": str(data["curator2"])},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    active = session.query(CuratorAssignment).filter_by(revoked_at=None).all()
    assert [item.user_id for item in active] == [data["curator2"]]
    not_curator = client.post(
        f"/api/groups/{data['group1']}/curator",
        json={"user_id": str(data["owner"])},
        headers=headers,
    )
    assert not_curator.status_code == 400
    assert "curator.revoked" in _actions(session)
    _login(client, "curator@example.test")
    assert client.get(f"/api/groups/{data['group1']}").status_code == 403
    _login(client, "curator2@example.test")
    assert client.get(f"/api/groups/{data['group1']}").status_code == 200


def test_head_sees_only_own_department_summary_and_cannot_manage(setup) -> None:
    client, data, _session = setup
    headers = _login(client, "head@example.test")
    summary = client.get(f"/api/departments/{data['dept1']}/summary")
    assert summary.status_code == 200, summary.text
    assert summary.json()["student_count"] == 2
    assert [group["name"] for group in summary.json()["groups"]] == ["Ф-202"]
    assert client.get(f"/api/departments/{data['dept2']}/summary").status_code == 403
    departments = client.get("/api/departments").json()
    assert [dept["code"] for dept in departments] == ["IT"]
    assert client.get("/api/users").status_code == 403
    response = client.post(
        f"/api/groups/{data['group1']}/members",
        json={"last_name": "Новиков", "first_name": "Пётр"},
        headers=headers,
    )
    assert response.status_code == 403
    response = client.post(
        f"/api/groups/{data['group1']}/starosta",
        json={"student_profile_id": str(data["p1"])},
        headers=headers,
    )
    assert response.status_code == 403


def test_owner_assigns_department_head(setup) -> None:
    client, data, session = setup
    headers = _login(client, "owner@example.test")
    created = client.post(
        "/api/users",
        json={
            "email": "head2@example.test",
            "full_name": "Заведующий 2",
            "password": PASSWORD,
            "role": "department_head",
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    response = client.post(
        f"/api/departments/{data['dept1']}/head",
        json={"user_id": created.json()["id"]},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    active = session.query(DepartmentHeadAssignment).filter_by(revoked_at=None).all()
    assert [str(item.user_id) for item in active] == [created.json()["id"]]
    actions = _actions(session)
    assert actions.count("department_head.revoked") == 1
    assert "department_head.assigned" in actions
    _login(client, "head@example.test")
    assert client.get(f"/api/departments/{data['dept1']}/summary").status_code == 403


def test_owner_blocks_and_unblocks_account(setup) -> None:
    client, data, session = setup
    headers = _login(client, "owner@example.test")
    blocked = client.post(f"/api/users/{data['curator']}/block", headers=headers)
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["is_blocked"] is True
    login = client.post(
        "/api/auth/login", json={"email": "curator@example.test", "password": PASSWORD}
    )
    assert login.status_code == 403
    assert login.json()["error"]["code"] == "account_blocked"
    assert client.post(f"/api/users/{data['owner']}/block", headers=headers).status_code == 400
    unblocked = client.post(f"/api/users/{data['curator']}/unblock", headers=headers)
    assert unblocked.status_code == 200, unblocked.text
    assert unblocked.json()["is_blocked"] is False
    actions = _actions(session)
    assert "user.blocked" in actions
    assert "user.unblocked" in actions
    _login(client, "curator@example.test")


def test_owner_links_student_account_to_profile(setup) -> None:
    client, data, session = setup
    headers = _login(client, "owner@example.test")
    created = client.post(
        "/api/users",
        json={
            "email": "s2@example.test",
            "full_name": "Студент 2",
            "password": PASSWORD,
            "role": "student",
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    user_id = created.json()["id"]
    assert created.json()["student_profile_id"] is None
    taken = client.post(
        f"/api/users/{user_id}/link-profile",
        json={"student_profile_id": str(data["p1"])},
        headers=headers,
    )
    assert taken.status_code == 409
    linked = client.post(
        f"/api/users/{user_id}/link-profile",
        json={"student_profile_id": str(data["p2"])},
        headers=headers,
    )
    assert linked.status_code == 200, linked.text
    assert linked.json()["student_profile_id"] == str(data["p2"])
    not_student = client.post(
        f"/api/users/{data['curator']}/link-profile",
        json={"student_profile_id": str(data["p3"])},
        headers=headers,
    )
    assert not_student.status_code == 400
    assert "user.profile_linked" in _actions(session)
    _login(client, "s2@example.test")
    assert client.get(f"/api/students/{data['p2']}").status_code == 200
    assert client.get(f"/api/students/{data['p3']}").status_code == 403


def test_duplicate_email_and_weak_password_rejected(setup) -> None:
    client, _data, session = setup
    headers = _login(client, "owner@example.test")
    duplicate = client.post(
        "/api/users",
        json={
            "email": "CURATOR@example.test",
            "full_name": "Дубликат",
            "password": PASSWORD,
            "role": "curator",
        },
        headers=headers,
    )
    assert duplicate.status_code == 409
    weak = client.post(
        "/api/users",
        json={
            "email": "weak@example.test",
            "full_name": "Слабый пароль",
            "password": "short",
            "role": "curator",
        },
        headers=headers,
    )
    assert weak.status_code == 422
    assert session.query(User).filter_by(email="weak@example.test").one_or_none() is None
    assert "user.created" not in _actions(session)