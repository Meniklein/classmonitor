from __future__ import annotations

import uuid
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

PASSWORD = 'password123'
DAY = '2026-12-10'


class FakeRedis:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def setex(self, key: str, _ttl: int, value: str) -> None:
        self._data[key] = value

    def set(self, key: str, value: str) -> bool:
        self._data[key] = value
        return True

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
    dept1 = Department(name='Информационные технологии', code='IT')
    dept2 = Department(name='Математика', code='MATH')
    group1 = Group(name='Ф-202', department=dept1, schedule_name='Ф-202')
    group2 = Group(name='М-101', department=dept2)
    p1 = StudentProfile(last_name='Лапин', first_name='Михаил')
    p2 = StudentProfile(last_name='Сидоров', first_name='Иван')
    p3 = StudentProfile(last_name='Петрова', first_name='Анна')
    p4 = StudentProfile(last_name='Чужой', first_name='Студент')
    session.add_all([dept1, dept2, group1, group2, p1, p2, p3, p4])
    session.commit()
    session.add_all(
        [
            GroupMembership(group_id=group1.id, student_profile_id=p1.id),
            GroupMembership(group_id=group1.id, student_profile_id=p2.id),
            GroupMembership(group_id=group1.id, student_profile_id=p3.id),
            GroupMembership(group_id=group2.id, student_profile_id=p4.id),
        ]
    )
    owner = _user('owner@example.test', 'Владелец', UserRole.OWNER)
    head = _user('head@example.test', 'Заведующий', UserRole.DEPARTMENT_HEAD)
    curator = _user('curator@example.test', 'Куратор', UserRole.CURATOR)
    curator2 = _user('curator2@example.test', 'Куратор 2', UserRole.CURATOR)
    s1 = _user('s1@example.test', 'Староста', UserRole.STUDENT, p1)
    s2 = _user('s2@example.test', 'Студент', UserRole.STUDENT, p2)
    session.add_all([owner, head, curator, curator2, s1, s2])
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
        'group1': group1.id,
        'group2': group2.id,
        'p1': p1.id,
        'p2': p2.id,
        'p3': p3.id,
        'p4': p4.id,
    }


@pytest.fixture()
def setup() -> Iterator[tuple[TestClient, dict, Session]]:
    engine = create_engine(
        'sqlite:///:memory:',
        connect_args={'check_same_thread': False},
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
    response = client.post('/api/auth/login', json={'email': email, 'password': PASSWORD})
    assert response.status_code == 200, response.text
    return {'X-CSRF-Token': response.json()['csrf_token']}


def _create(
    client, data, headers, student_id, value=4, subject='Информатика', date=DAY, comment=None
):
    return client.post(
        f"/api/grades/groups/{data['group1']}",
        json={
            'student_profile_id': str(student_id),
            'subject': subject,
            'date': date,
            'value': value,
            'comment': comment,
        },
        headers=headers,
    )


def test_curator_creates_grade_and_student_sees_own(setup) -> None:
    client, data, _session = setup
    headers = _login(client, 'curator@example.test')
    response = _create(client, data, headers, data['p2'], value=4)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body['subject'] == 'Информатика'
    assert body['value'] == 4
    assert body['created_by_name'] == 'Куратор'
    assert body['student_name'] == 'Сидоров Иван'
    _login(client, 's2@example.test')
    mine = client.get('/api/grades/me')
    assert mine.status_code == 200, mine.text
    assert mine.json()['average'] == 4
    assert len(mine.json()['grades']) == 1
    assert mine.json()['grades'][0]['subject'] == 'Информатика'
    _login(client, 'curator@example.test')
    by_student = client.get(f"/api/grades/students/{data['p2']}")
    assert by_student.status_code == 200, by_student.text
    assert len(by_student.json()['grades']) == 1


def test_grade_value_scale_is_validated(setup) -> None:
    client, data, _session = setup
    headers = _login(client, 'curator@example.test')
    assert _create(client, data, headers, data['p2'], value=6).status_code == 422
    assert _create(client, data, headers, data['p2'], value=-1).status_code == 422
    blank = _create(client, data, headers, data['p2'], subject='   ')
    assert blank.status_code == 400
    assert _create(client, data, headers, data['p2'], value=5).status_code == 201
    assert _create(client, data, headers, data['p2'], value=0).status_code == 422


def test_starosta_needs_can_manage_grades(setup) -> None:
    client, data, session = setup
    headers = _login(client, 's1@example.test')
    assert _create(client, data, headers, data['p2']).status_code == 403
    assignment = session.query(StarostaAssignment).one()
    assignment.can_manage_grades = True
    session.commit()
    created = _create(client, data, headers, data['p2'], value=5)
    assert created.status_code == 201, created.text
    assert created.json()['created_by_name'] == 'Староста'


def test_curator_correction_keeps_history(setup) -> None:
    client, data, session = setup
    headers = _login(client, 'curator@example.test')
    created = _create(client, data, headers, data['p2'], value=4)
    assert created.status_code == 201, created.text
    grade_id = created.json()['id']
    updated = client.patch(f'/api/grades/{grade_id}', json={'value': 5}, headers=headers)
    assert updated.status_code == 200, updated.text
    assert updated.json()['value'] == 5
    assert updated.json()['updated_by_name'] == 'Куратор'
    history = client.get(f'/api/grades/{grade_id}/history')
    assert history.status_code == 200, history.text
    actions = {item['action'] for item in history.json()}
    assert actions == {'grade.created', 'grade.updated'}
    correction = next(item for item in history.json() if item['action'] == 'grade.updated')
    assert correction['old_values']['value'] == 4
    assert correction['new_values']['value'] == 5
    assert correction['actor_name'] == 'Куратор'
    assert session.query(AuditLog).filter_by(action='grade.updated').count() == 1
    assert session.query(AuditLog).filter_by(action='grade.created').count() == 1


def test_curator_deletes_grade_and_foreign_curator_cannot(setup) -> None:
    client, data, session = setup
    headers = _login(client, 'curator@example.test')
    created = _create(client, data, headers, data['p2'], value=4)
    assert created.status_code == 201, created.text
    grade_id = created.json()['id']
    foreign_headers = _login(client, 'curator2@example.test')
    assert client.delete(f'/api/grades/{grade_id}', headers=foreign_headers).status_code == 403
    headers = _login(client, 'curator@example.test')
    deleted = client.delete(f'/api/grades/{grade_id}', headers=headers)
    assert deleted.status_code == 204, deleted.text
    assert client.get(f"/api/grades/groups/{data['group1']}").json()['grades'] == []
    assert session.query(AuditLog).filter_by(action='grade.deleted').count() == 1


def test_group_average_and_subjects(setup) -> None:
    client, data, _session = setup
    headers = _login(client, 'curator@example.test')
    first = _create(client, data, headers, data['p2'], value=4, subject='Информатика')
    assert first.status_code == 201
    second = _create(
        client, data, headers, data['p2'], value=3, subject='Прикладная математика'
    )
    assert second.status_code == 201
    response = client.get(f"/api/grades/groups/{data['group1']}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['average'] == 3.5
    assert body['subjects'] == ['Информатика', 'Прикладная математика']
    assert len(body['grades']) == 2
    assert body['permissions'] == {'can_manage_grades': True}


def test_scope_csrf_and_unauthenticated(setup) -> None:
    client, data, _session = setup
    assert client.get('/api/grades/me').status_code == 401
    headers = _login(client, 'curator@example.test')
    no_csrf = client.post(
        f"/api/grades/groups/{data['group1']}",
        json={
            'student_profile_id': str(data['p2']),
            'subject': 'Информатика',
            'date': DAY,
            'value': 4,
        },
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()['error']['code'] == 'csrf_invalid'
    _login(client, 'curator2@example.test')
    assert client.get(f"/api/grades/groups/{data['group1']}").status_code == 403
    _login(client, 's2@example.test')
    assert client.get(f"/api/grades/groups/{data['group1']}").status_code == 403
    assert client.get(f"/api/grades/students/{data['p3']}").status_code == 403
    assert client.get(f"/api/grades/students/{data['p2']}").status_code == 200
    _login(client, 'head@example.test')
    assert client.get(f"/api/grades/groups/{data['group1']}").status_code == 403
    assert client.get(f"/api/grades/students/{data['p2']}").status_code == 403
    _login(client, 'owner@example.test')
    assert client.get(f"/api/grades/students/{data['p2']}").status_code == 200
    headers = _login(client, 'curator@example.test')
    missing = client.patch(f"/api/grades/{uuid.uuid4()}", json={'value': 5}, headers=headers)
    assert missing.status_code == 404


def test_non_member_and_foreign_group(setup) -> None:
    client, data, _session = setup
    headers = _login(client, 'curator@example.test')
    foreign_student = _create(client, data, headers, data['p4'])
    assert foreign_student.status_code == 400
    foreign_group = client.post(
        f"/api/grades/groups/{data['group2']}",
        json={
            'student_profile_id': str(data['p4']),
            'subject': 'Информатика',
            'date': DAY,
            'value': 4,
        },
        headers=headers,
    )
    assert foreign_group.status_code == 403