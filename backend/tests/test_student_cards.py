from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import get_db_session, get_redis
from app.core.security import hash_password
from app.main import create_app
from app.models import (
    AttendanceEntry,
    AttendanceLesson,
    AttendanceStatus,
    Base,
    CuratorAssignment,
    Department,
    DepartmentHeadAssignment,
    Grade,
    Group,
    GroupMembership,
    StarostaAssignment,
    StudentProfile,
    User,
    UserRole,
)

PASSWORD = 'password123'
DAY = date(2026, 12, 10)
EARLIER = date(2026, 12, 1)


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
    lesson2 = AttendanceLesson(
        group_id=group1.id, date=DAY, week_parity='even', lesson_number=2,
        subject='Информатика', hours=2, version=1, marked_by_user_id=curator.id,
    )
    lesson3 = AttendanceLesson(
        group_id=group1.id, date=DAY, week_parity='even', lesson_number=3,
        subject='Математика', hours=2, version=1, marked_by_user_id=curator.id,
    )
    earlier = AttendanceLesson(
        group_id=group1.id, date=EARLIER, week_parity='odd', lesson_number=1,
        subject='Информатика', hours=2, version=1, marked_by_user_id=curator.id,
    )
    session.add_all([lesson2, lesson3, earlier])
    session.commit()
    session.add_all(
        [
            AttendanceEntry(
                lesson_id=lesson2.id, student_profile_id=p1.id,
                status=AttendanceStatus.PRESENT, missed_hours=0,
            ),
            AttendanceEntry(
                lesson_id=lesson2.id, student_profile_id=p2.id,
                status=AttendanceStatus.UNEXCUSED, missed_hours=2,
            ),
            AttendanceEntry(
                lesson_id=lesson2.id, student_profile_id=p3.id,
                status=AttendanceStatus.EXCUSED, comment='Справка', missed_hours=2,
            ),
            AttendanceEntry(
                lesson_id=lesson3.id, student_profile_id=p2.id,
                status=AttendanceStatus.EXCUSED, comment='Справка', missed_hours=2,
            ),
            AttendanceEntry(
                lesson_id=earlier.id, student_profile_id=p2.id,
                status=AttendanceStatus.UNEXCUSED, missed_hours=2,
            ),
            Grade(
                group_id=group1.id, student_profile_id=p2.id, subject='Информатика',
                date=DAY, value=4, created_by_user_id=curator.id,
                updated_by_user_id=curator.id,
            ),
            Grade(
                group_id=group1.id, student_profile_id=p2.id, subject='Математика',
                date=DAY, value=3, created_by_user_id=curator.id,
                updated_by_user_id=curator.id,
            ),
            Grade(
                group_id=group1.id, student_profile_id=p3.id, subject='Информатика',
                date=DAY, value=5, created_by_user_id=curator.id,
                updated_by_user_id=curator.id,
            ),
        ]
    )
    session.commit()
    return {
        'dept1': dept1.id,
        'dept2': dept2.id,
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


def test_student_cabinet_totals_absences_and_grades(setup) -> None:
    client, data, _session = setup
    _login(client, 's2@example.test')
    response = client.get('/api/cards/me')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['student']['full_name'] == 'Сидоров Иван'
    assert body['groups'] == [{'id': str(data['group1']), 'name': 'Ф-202'}]
    assert body['totals']['excused_hours'] == 2
    assert body['totals']['unexcused_hours'] == 4
    assert body['totals']['total_missed_hours'] == 6
    assert body['totals']['excused_count'] == 1
    assert body['totals']['unexcused_count'] == 2
    assert len(body['absences']) == 3
    assert {item['subject'] for item in body['absences']} == {'Информатика', 'Математика'}
    assert body['average'] == 3.5
    assert body['grades_count'] == 2


def test_curator_card_matches_student_cabinet(setup) -> None:
    client, data, _session = setup
    _login(client, 's2@example.test')
    mine = client.get('/api/cards/me').json()
    _login(client, 'curator@example.test')
    card = client.get(f"/api/cards/students/{data['p2']}")
    assert card.status_code == 200, card.text
    assert card.json()['totals'] == mine['totals']
    assert card.json()['absences'] == mine['absences']
    assert card.json()['average'] == mine['average']
    group = client.get(f"/api/cards/groups/{data['group1']}")
    assert group.status_code == 200, group.text
    row = next(
        item for item in group.json()['students']
        if item['student']['id'] == str(data['p2'])
    )
    assert row['totals'] == mine['totals']
    assert row['average'] == 3.5
    assert row['absences_count'] == 3


def test_period_and_subject_filters(setup) -> None:
    client, data, _session = setup
    _login(client, 's2@example.test')
    period = client.get('/api/cards/me?date_from=2026-12-10&date_to=2026-12-10')
    assert period.status_code == 200, period.text
    assert period.json()['totals']['total_missed_hours'] == 4
    assert len(period.json()['absences']) == 2
    subject = client.get(
        '/api/cards/me', params={'date_from': '2026-12-10', 'subject': 'Информатика'}
    )
    assert subject.status_code == 200, subject.text
    assert subject.json()['totals']['unexcused_hours'] == 2
    assert subject.json()['totals']['excused_hours'] == 0
    assert subject.json()['average'] == 4
    assert subject.json()['grades_count'] == 1
    invalid = client.get('/api/cards/me?date_from=2026-12-10&date_to=2026-12-01')
    assert invalid.status_code == 400


def test_scope_and_department_aggregate_only(setup) -> None:
    client, data, session = setup
    assert client.get('/api/cards/me').status_code == 401
    _login(client, 's2@example.test')
    assert client.get(f"/api/cards/students/{data['p3']}").status_code == 403
    assert client.get(f"/api/cards/students/{data['p2']}").status_code == 200
    assert client.get(f"/api/cards/groups/{data['group1']}").status_code == 403
    _login(client, 'head@example.test')
    assert client.get(f"/api/cards/students/{data['p2']}").status_code == 403
    assert client.get(f"/api/cards/groups/{data['group1']}").status_code == 403
    summary = client.get(f"/api/cards/departments/{data['dept1']}")
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body['student_count'] == 3
    assert body['totals']['excused_hours'] == 4
    assert body['totals']['unexcused_hours'] == 4
    assert body['average'] == 4
    assert 'Сидоров' not in summary.text
    assert 'Петрова' not in summary.text
    assert client.get(f"/api/cards/departments/{data['dept2']}").status_code == 403
    _login(client, 'curator2@example.test')
    assert client.get(f"/api/cards/groups/{data['group1']}").status_code == 403
    assert client.get(f"/api/cards/students/{data['p2']}").status_code == 403
    _login(client, 'curator@example.test')
    assert client.get(f"/api/cards/departments/{data['dept1']}").status_code == 403
    _login(client, 's1@example.test')
    assert client.get(f"/api/cards/students/{data['p2']}").status_code == 403
    assignment = session.query(StarostaAssignment).one()
    assignment.can_manage_grades = True
    session.commit()
    assert client.get(f"/api/cards/students/{data['p2']}").status_code == 200
    _login(client, 'owner@example.test')
    assert client.get(f"/api/cards/students/{data['p4']}").status_code == 200
    assert client.get(f"/api/cards/departments/{data['dept2']}").status_code == 200
    assert client.get(f'/api/cards/students/{uuid.uuid4()}').status_code == 404