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


def _lesson(group, day, number, subject, curator) -> AttendanceLesson:
    return AttendanceLesson(
        group_id=group.id,
        date=day,
        week_parity='even',
        lesson_number=number,
        subject=subject,
        hours=2,
        version=1,
        marked_by_user_id=curator.id,
    )


def _entry(lesson, profile, status, hours=0, comment=None) -> AttendanceEntry:
    return AttendanceEntry(
        lesson_id=lesson.id,
        student_profile_id=profile.id,
        status=status,
        comment=comment,
        missed_hours=hours,
    )


def _grade(group, profile, subject, value, curator) -> Grade:
    return Grade(
        group_id=group.id,
        student_profile_id=profile.id,
        subject=subject,
        date=DAY,
        value=value,
        created_by_user_id=curator.id,
        updated_by_user_id=curator.id,
    )


def _seed(session: Session) -> dict:
    dept1 = Department(name='Информационные технологии', code='IT')
    dept2 = Department(name='Математика', code='MATH')
    group1 = Group(name='Ф-202', department=dept1, schedule_name='Ф-202')
    group1b = Group(name='Ф-203', department=dept1)
    group2 = Group(name='М-101', department=dept2)
    p1 = StudentProfile(last_name='Лапин', first_name='Михаил')
    p2 = StudentProfile(last_name='Сидоров', first_name='Иван')
    p3 = StudentProfile(last_name='Петрова', first_name='Анна')
    p4 = StudentProfile(last_name='Чужой', first_name='Студент')
    p5 = StudentProfile(last_name='Козлова', first_name='Ольга')
    session.add_all([dept1, dept2, group1, group1b, group2, p1, p2, p3, p4, p5])
    session.commit()
    session.add_all([
        GroupMembership(group_id=group1.id, student_profile_id=p1.id),
        GroupMembership(group_id=group1.id, student_profile_id=p2.id),
        GroupMembership(group_id=group1.id, student_profile_id=p3.id),
        GroupMembership(group_id=group1b.id, student_profile_id=p5.id),
        GroupMembership(group_id=group2.id, student_profile_id=p4.id),
    ])
    owner = _user('owner@example.test', 'Владелец', UserRole.OWNER)
    head = _user('head@example.test', 'Заведующий', UserRole.DEPARTMENT_HEAD)
    curator = _user('curator@example.test', 'Куратор', UserRole.CURATOR)
    curator2 = _user('curator2@example.test', 'Куратор 2', UserRole.CURATOR)
    s2 = _user('s2@example.test', 'Студент', UserRole.STUDENT, p2)
    session.add_all([owner, head, curator, curator2, s2])
    session.commit()
    session.add_all([
        DepartmentHeadAssignment(department_id=dept1.id, user_id=head.id),
        CuratorAssignment(group_id=group1.id, user_id=curator.id),
    ])
    info_day = _lesson(group1, DAY, 2, 'Информатика', curator)
    math_day = _lesson(group1, DAY, 3, 'Математика', curator)
    info_earlier = _lesson(group1, EARLIER, 1, 'Информатика', curator)
    other_group_lesson = _lesson(group1b, DAY, 2, 'Информатика', curator)
    foreign_lesson = _lesson(group2, DAY, 2, 'Информатика', curator)
    session.add_all([
        info_day, math_day, info_earlier, other_group_lesson, foreign_lesson,
    ])
    session.commit()
    present = AttendanceStatus.PRESENT
    excused = AttendanceStatus.EXCUSED
    unexcused = AttendanceStatus.UNEXCUSED
    session.add_all([
        _entry(info_day, p1, present),
        _entry(info_day, p2, unexcused, 2),
        _entry(info_day, p3, excused, 2, 'Справка'),
        _entry(math_day, p1, present),
        _entry(math_day, p2, excused, 2, 'Справка'),
        _entry(math_day, p3, present),
        _entry(info_earlier, p1, present),
        _entry(info_earlier, p2, unexcused, 2),
        _entry(info_earlier, p3, present),
        _entry(other_group_lesson, p5, unexcused, 2),
        _entry(foreign_lesson, p4, unexcused, 2),
        _grade(group1, p2, 'Информатика', 4, curator),
        _grade(group1, p2, 'Математика', 1, curator),
        _grade(group1, p3, 'Информатика', 5, curator),
        _grade(group1b, p5, 'Информатика', 4, curator),
        _grade(group2, p4, 'Информатика', 1, curator),
    ])
    session.commit()
    return {
        'dept1': dept1.id,
        'dept2': dept2.id,
        'group1': group1.id,
        'group1b': group1b.id,
        'group2': group2.id,
        'p2': p2.id,
    }


@pytest.fixture()
def setup() -> Iterator[tuple[TestClient, dict]]:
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
        yield client, data
    finally:
        session.close()


def _login(client: TestClient, email: str) -> None:
    response = client.post('/api/auth/login', json={'email': email, 'password': PASSWORD})
    assert response.status_code == 200, response.text


def _student(body: dict, profile_id) -> dict:
    return next(
        item for item in body['students'] if item['student']['id'] == str(profile_id)
    )


def test_group_summary_dynamics_subjects_and_signals(setup) -> None:
    client, data = setup
    _login(client, 'curator@example.test')
    response = client.get(f"/api/analytics/groups/{data['group1']}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['thresholds'] == {
        'unexcused_hours': 8,
        'total_missed_hours': 16,
        'attendance_rate': 80,
        'average_grade': 3,
    }
    assert 'present_count / marked_entries' in body['formulas']['attendance_rate']
    assert body['student_count'] == 3
    summary = body['summary']
    assert summary['totals']['excused_hours'] == 4
    assert summary['totals']['unexcused_hours'] == 4
    assert summary['totals']['total_missed_hours'] == 8
    assert summary['totals']['present_count'] == 5
    assert summary['totals']['marked_entries'] == 9
    assert summary['attendance_rate'] == 55.56
    assert summary['average'] == 3.33
    assert summary['grades_count'] == 3
    assert {item['metric'] for item in summary['signals']} == {'attendance_rate'}
    dynamics = {item['date']: item for item in body['dynamics']}
    assert dynamics['2026-12-01']['totals']['total_missed_hours'] == 2
    assert dynamics['2026-12-01']['average'] is None
    assert dynamics['2026-12-10']['totals']['total_missed_hours'] == 6
    assert dynamics['2026-12-10']['average'] == 3.33
    subjects = {item['subject']: item for item in body['subjects']}
    assert subjects['Информатика']['totals']['total_missed_hours'] == 6
    assert subjects['Информатика']['attendance_rate'] == 50
    assert subjects['Информатика']['average'] == 4.5
    assert subjects['Математика']['totals']['excused_hours'] == 2
    assert subjects['Математика']['attendance_rate'] == 66.67
    assert subjects['Математика']['average'] == 1
    student = _student(body, data['p2'])
    assert student['attendance_rate'] == 0
    assert student['average'] == 2.5
    assert {item['metric'] for item in student['signals']} == {
        'attendance_rate', 'average_grade',
    }
    reasons = ' '.join(item['reason'] for item in student['signals'])
    assert '0%' in reasons and '80%' in reasons
    assert '2.5' in reasons and 'порога 3' in reasons
    assert body['students_with_signals'] == 2
    custom = client.get(
        f"/api/analytics/groups/{data['group1']}",
        params={
            'unexcused_hours_threshold': 4,
            'total_missed_hours_threshold': 6,
            'attendance_rate_threshold': 0,
            'average_grade_threshold': 2,
        },
    )
    assert custom.status_code == 200, custom.text
    custom_student = _student(custom.json(), data['p2'])
    assert {item['metric'] for item in custom_student['signals']} == {
        'unexcused_hours', 'total_missed_hours',
    }


def test_period_subject_filters_and_validation(setup) -> None:
    client, data = setup
    _login(client, 'curator@example.test')
    period = client.get(
        f"/api/analytics/groups/{data['group1']}",
        params={'date_from': '2026-12-10', 'date_to': '2026-12-10'},
    )
    assert period.status_code == 200, period.text
    assert period.json()['summary']['totals']['total_missed_hours'] == 6
    assert [item['date'] for item in period.json()['dynamics']] == ['2026-12-10']
    subject = client.get(
        f"/api/analytics/groups/{data['group1']}",
        params={'subject': 'информатика'},
    )
    assert subject.status_code == 200, subject.text
    assert subject.json()['summary']['totals']['excused_hours'] == 2
    assert subject.json()['summary']['totals']['unexcused_hours'] == 4
    assert subject.json()['summary']['average'] == 4.5
    assert [item['subject'] for item in subject.json()['subjects']] == ['Информатика']
    invalid = client.get(
        f"/api/analytics/groups/{data['group1']}",
        params={'date_from': '2026-12-10', 'date_to': '2026-12-01'},
    )
    assert invalid.status_code == 400
    bad_threshold = client.get(
        f"/api/analytics/groups/{data['group1']}",
        params={'attendance_rate_threshold': 101},
    )
    assert bad_threshold.status_code == 422


def test_department_comparison_and_scope(setup) -> None:
    client, data = setup
    assert client.get(f"/api/analytics/groups/{data['group1']}").status_code == 401
    _login(client, 's2@example.test')
    assert client.get(f"/api/analytics/groups/{data['group1']}").status_code == 403
    assert client.get(f"/api/analytics/departments/{data['dept1']}").status_code == 403
    _login(client, 'head@example.test')
    assert client.get(f"/api/analytics/groups/{data['group1']}").status_code == 403
    response = client.get(f"/api/analytics/departments/{data['dept1']}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['student_count'] == 4
    assert body['summary']['totals']['excused_hours'] == 4
    assert body['summary']['totals']['unexcused_hours'] == 6
    assert body['summary']['totals']['total_missed_hours'] == 10
    assert body['summary']['attendance_rate'] == 50
    assert body['summary']['average'] == 3.5
    groups = {item['group']['name']: item for item in body['groups']}
    assert set(groups) == {'Ф-202', 'Ф-203'}
    assert groups['Ф-203']['student_count'] == 1
    assert groups['Ф-203']['average'] == 4
    assert {item['metric'] for item in groups['Ф-203']['signals']} == {'attendance_rate'}
    for name in ('Сидоров', 'Петрова', 'Козлова', 'Чужой'):
        assert name not in response.text
    assert client.get(f"/api/analytics/departments/{data['dept2']}").status_code == 403
    _login(client, 'curator2@example.test')
    assert client.get(f"/api/analytics/groups/{data['group1']}").status_code == 403
    _login(client, 'curator@example.test')
    assert client.get(f"/api/analytics/departments/{data['dept1']}").status_code == 403
    _login(client, 'owner@example.test')
    assert client.get(f"/api/analytics/groups/{data['group2']}").status_code == 200
    assert client.get(f"/api/analytics/departments/{data['dept2']}").status_code == 200
    assert client.get(f'/api/analytics/groups/{uuid.uuid4()}').status_code == 404
    assert client.get(f'/api/analytics/departments/{uuid.uuid4()}').status_code == 404