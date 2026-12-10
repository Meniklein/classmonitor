from __future__ import annotations

import copy
import os
import sys
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
)

from seed_demo import DEFAULT_PASSWORD, seed_demo  # noqa: E402

from app.api.schedule import get_schedule_service  # noqa: E402
from app.config import Settings  # noqa: E402
from app.core.auth import get_db_session, get_redis  # noqa: E402
from app.core.schedule import ScheduleService  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import AuditLog, Base  # noqa: E402

PASSWORD = DEFAULT_PASSWORD
DAY = "2026-12-10"
REPLACEMENTS = {
    "type": "replacements",
    "lessons": [
        {
            "display_number": "2",
            "time": "09.45-11.20",
            "subject": "Пр. Экономика организации",
            "teacher": "Боровская Ю.В",
            "room": "дист",
        },
        {
            "display_number": "3",
            "time": "11.50-13.25",
            "subject": "Пр. Экономика организации",
            "teacher": "Боровская Ю.В",
            "room": "дист",
        },
        {
            "display_number": "4",
            "time": "13.35-15.10",
            "subject": "Информационные технологии",
            "teacher": "Барткулашвили Д.М.",
            "room": "дист210",
        },
    ],
}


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


def _snapshot() -> dict:
    return {
        "source": "snapshot",
        "snapshotAt": DAY,
        "groups": {"groups": ["Ф-202"]},
        "days": [
            {
                "group": "Ф-202",
                "date": DAY,
                "week": "even",
                "response": copy.deepcopy(REPLACEMENTS),
            }
        ],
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
    data = seed_demo(session, PASSWORD)
    fake = FakeRedis()
    service = ScheduleService(
        Settings(schedule_offline=True),
        fake,  # type: ignore[arg-type]
        snapshot=_snapshot(),
        snapshot_loaded=True,
    )

    def _override_db() -> Iterator[Session]:
        yield session

    app = create_app()
    app.dependency_overrides[get_db_session] = _override_db
    app.dependency_overrides[get_redis] = lambda: fake
    app.dependency_overrides[get_schedule_service] = lambda: service
    client = TestClient(app)
    try:
        yield client, data, session
    finally:
        session.close()


def _login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def _lesson(body: dict, number: int) -> dict:
    return next(item for item in body["lessons"] if item["lesson_number"] == number)


def _entries(lesson: dict) -> dict:
    return {item["student_profile_id"]: item for item in lesson["entries"]}


def _day_url(data: dict) -> str:
    return f"/api/attendance/groups/{data['group_id']}/day?date={DAY}&week=even"


def _actions(session: Session) -> list[str]:
    return [log.action for log in session.query(AuditLog).all()]


def test_acceptance_scenario(setup) -> None:
    client, data, session = setup
    group_id = data['group_id']

    # Староста: расписание с заменами, уважительный и неуважительный пропуски.
    headers = _login(client, 'starosta@example.test')
    day = client.get(_day_url(data))
    assert day.status_code == 200, day.text
    assert day.json()['schedule']['type'] == 'replacements'
    assert day.json()['unmarked_lesson_numbers'] == [2, 3, 4]
    assert day.json()['permissions'] == {
        'can_mark_attendance': True,
        'can_mark_excused': True,
    }
    saved = client.put(
        f'/api/attendance/groups/{group_id}/lessons/2',
        json={
            'date': DAY,
            'week': 'even',
            'expected_version': 0,
            'absent': [
                {'student_profile_id': data['student_profile_id'], 'status': 'unexcused'},
                {
                    'student_profile_id': data['excused_profile_id'],
                    'status': 'excused',
                    'comment': 'Справка',
                },
            ],
        },
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    entries = _entries(_lesson(saved.json(), 2))
    assert entries[data['student_profile_id']]['status'] == 'unexcused'
    assert entries[data['excused_profile_id']]['status'] == 'excused'
    assert entries[data['starosta_profile_id']]['status'] == 'present'

    # Куратор: видит журнал, исправляет с историей, добавляет оценку.
    curator_headers = _login(client, 'curator@example.test')
    corrected = client.put(
        f'/api/attendance/groups/{group_id}/lessons/2',
        json={
            'date': DAY,
            'week': 'even',
            'expected_version': 1,
            'absent': [
                {
                    'student_profile_id': data['excused_profile_id'],
                    'status': 'excused',
                    'comment': 'Справка',
                }
            ],
        },
        headers=curator_headers,
    )
    assert corrected.status_code == 200, corrected.text
    lesson = _lesson(corrected.json(), 2)
    assert lesson['version'] == 2
    assert _entries(lesson)[data['student_profile_id']]['status'] == 'present'
    history = client.get(
        f'/api/attendance/groups/{group_id}/lessons/2/history?date={DAY}'
    )
    assert history.status_code == 200, history.text
    changes = [
        item
        for item in history.json()
        if item['student_profile_id'] == data['student_profile_id']
        and item['old_values']
        and item['old_values']['status'] == 'unexcused'
    ]
    assert len(changes) == 1
    assert changes[0]['new_values']['status'] == 'present'
    assert changes[0]['actor_name'] == 'Демо-куратор'
    grade = client.post(
        f'/api/grades/groups/{group_id}',
        json={
            'student_profile_id': data['student_profile_id'],
            'subject': 'Пр. Экономика организации',
            'date': DAY,
            'value': 4,
        },
        headers=curator_headers,
    )
    assert grade.status_code == 201, grade.text
    assert grade.json()['value'] == 4
    analytics = client.get(f'/api/analytics/groups/{group_id}')
    assert analytics.status_code == 200, analytics.text
    assert analytics.json()['student_count'] == 16

    # Студент: видит свои данные.
    _login(client, 'student@example.test')
    card = client.get('/api/cards/me')
    assert card.status_code == 200, card.text
    assert card.json()['student']['full_name'] == 'Студентов Демо'
    # Демо-журнал за 7–9.12: 2 ч уважительно и 4 ч неуважительно; правка куратора
    # за 10.12 новых пропусков не добавила.
    assert card.json()['totals']['excused_hours'] == 2
    assert card.json()['totals']['unexcused_hours'] == 4
    # Три демо-оценки (4, 5, 3) плюс добавленная куратором четвёрка.
    assert card.json()['grades_count'] == 4
    assert card.json()['average'] == 4
    my_grades = client.get('/api/grades/me')
    assert my_grades.status_code == 200, my_grades.text
    assert my_grades.json()['average'] == 4

    # Чужие группа и карточка отклоняются сервером.
    foreign_day = client.get(
        f"/api/attendance/groups/{data['other_group_id']}/day?date={DAY}&week=even"
    )
    assert foreign_day.status_code == 403
    foreign_card = client.get(f"/api/cards/students/{data['foreign_profile_id']}")
    assert foreign_card.status_code == 403

    # Заведующий: сводка и аналитика своего отделения.
    _login(client, 'head@example.test')
    summary = client.get(f"/api/departments/{data['department_id']}/summary")
    assert summary.status_code == 200, summary.text
    assert summary.json()['student_count'] == 16
    assert [item['name'] for item in summary.json()['groups']] == ['Ф-202 (демо)']
    dept_analytics = client.get(f"/api/analytics/departments/{data['department_id']}")
    assert dept_analytics.status_code == 200, dept_analytics.text
    assert 'summary' in dept_analytics.json()
    assert 'attendance.lesson_saved' in _actions(session)


def test_seed_demo_is_idempotent(setup) -> None:
    _client, data, session = setup
    from app.models import (
        AttendanceEntry,
        AttendanceLesson,
        CuratorAssignment,
        Grade,
        Group,
        StarostaAssignment,
        StudentProfile,
        User,
    )

    assert seed_demo(session, PASSWORD) == data
    assert session.query(User).count() == 6
    assert session.query(Group).count() == 2
    assert session.query(StudentProfile).count() == 17
    assert session.query(Grade).count() == 52
    assert session.query(AttendanceLesson).count() == 9
    assert session.query(AttendanceEntry).count() == 144
    assert session.query(CuratorAssignment).filter_by(revoked_at=None).count() == 1
    assert session.query(StarostaAssignment).filter_by(revoked_at=None).count() == 1
