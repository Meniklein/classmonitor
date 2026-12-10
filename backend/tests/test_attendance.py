from __future__ import annotations

import copy
import io
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.schedule import get_schedule_service
from app.config import Settings
from app.core.auth import get_db_session, get_redis
from app.core.schedule import ScheduleService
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
REPLACEMENTS = {
    'type': 'replacements',
    'lessons': [
        {
            'display_number': '2',
            'time': '09.45-11.20',
            'subject': 'Пр. Экономика организации',
            'teacher': 'Боровская Ю.В',
            'room': 'дист',
        },
        {
            'display_number': '3',
            'time': '11.50-13.25',
            'subject': 'Пр. Экономика организации',
            'teacher': 'Боровская Ю.В',
            'room': 'дист',
        },
        {
            'display_number': '4',
            'time': '13.35-15.10',
            'subject': 'Информационные технологии',
            'teacher': 'Барткулашвили Д.М.',
            'room': 'дист210',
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
        'source': 'snapshot',
        'snapshotAt': DAY,
        'groups': {'groups': ['Ф-202']},
        'days': [
            {'group': 'Ф-202', 'date': DAY, 'week': 'even', 'response': copy.deepcopy(REPLACEMENTS)}
        ],
    }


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
def setup() -> Iterator[tuple[TestClient, dict, Session, dict]]:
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
    snapshot = _snapshot()
    service = ScheduleService(
        Settings(schedule_offline=True),
        fake,  # type: ignore[arg-type]
        snapshot=snapshot,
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
        yield client, data, session, snapshot
    finally:
        session.close()


def _login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post('/api/auth/login', json={'email': email, 'password': PASSWORD})
    assert response.status_code == 200, response.text
    return {'X-CSRF-Token': response.json()['csrf_token']}


def _day_url(data: dict) -> str:
    return f"/api/attendance/groups/{data['group1']}/day?date={DAY}&week=even"


def _save(
    client: TestClient,
    data: dict,
    headers: dict,
    absent: list,
    version: int = 0,
    number: int = 2,
):
    return client.put(
        f"/api/attendance/groups/{data['group1']}/lessons/{number}",
        json={'date': DAY, 'week': 'even', 'expected_version': version, 'absent': absent},
        headers=headers,
    )


def _lesson(body: dict, number: int) -> dict:
    return next(item for item in body['lessons'] if item['lesson_number'] == number)


def _entries(lesson: dict) -> dict:
    return {item['student_profile_id']: item for item in lesson['entries']}


def test_unmarked_lessons_are_separate(setup) -> None:
    client, data, _session, _snapshot_data = setup
    _login(client, 's1@example.test')
    response = client.get(_day_url(data))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['schedule']['type'] == 'replacements'
    assert body['unmarked_lesson_numbers'] == [2, 3, 4]
    assert [item['state'] for item in body['lessons']] == ['unmarked'] * 3
    assert all(entry['status'] is None for item in body['lessons'] for entry in item['entries'])
    assert body['permissions'] == {'can_mark_attendance': True, 'can_mark_excused': True}


def test_starosta_saves_excused_and_unexcused_others_present(setup) -> None:
    client, data, session, _snapshot_data = setup
    headers = _login(client, 's1@example.test')
    response = _save(
        client,
        data,
        headers,
        [
            {'student_profile_id': str(data['p2']), 'status': 'unexcused'},
            {'student_profile_id': str(data['p3']), 'status': 'excused', 'comment': 'Справка'},
        ],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    lesson = _lesson(body, 2)
    entries = _entries(lesson)
    assert lesson['state'] == 'marked'
    assert lesson['version'] == 1
    assert lesson['hours'] == 2
    assert entries[str(data['p1'])]['status'] == 'present'
    assert entries[str(data['p1'])]['missed_hours'] == 0
    assert entries[str(data['p2'])]['status'] == 'unexcused'
    assert entries[str(data['p2'])]['missed_hours'] == 2
    assert entries[str(data['p3'])]['status'] == 'excused'
    assert entries[str(data['p3'])]['comment'] == 'Справка'
    assert entries[str(data['p3'])]['missed_hours'] == 2
    assert body['unmarked_lesson_numbers'] == [3, 4]
    actions = [log.action for log in session.query(AuditLog).all()]
    assert 'attendance.lesson_saved' in actions


def test_excused_requires_comment_and_member(setup) -> None:
    client, data, _session, _snapshot_data = setup
    headers = _login(client, 's1@example.test')
    no_comment = _save(
        client, data, headers, [{'student_profile_id': str(data['p3']), 'status': 'excused'}]
    )
    assert no_comment.status_code == 400
    assert no_comment.json()['error']['code'] == 'comment_required'
    foreign = _save(
        client, data, headers, [{'student_profile_id': str(data['p4']), 'status': 'unexcused'}]
    )
    assert foreign.status_code == 400
    not_in_schedule = _save(client, data, headers, [], number=9)
    assert not_in_schedule.status_code == 400
    assert not_in_schedule.json()['error']['code'] == 'lesson_not_in_schedule'


def test_excused_for_whole_day(setup) -> None:
    client, data, session, _snapshot_data = setup
    headers = _login(client, 's1@example.test')
    response = client.post(
        f"/api/attendance/groups/{data['group1']}/excused-day",
        json={
            'date': DAY,
            'week': 'even',
            'student_profile_id': str(data['p3']),
            'comment': 'Справка на день',
            'expected_versions': {'2': 0, '3': 0, '4': 0},
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['unmarked_lesson_numbers'] == []
    for lesson in body['lessons']:
        entries = _entries(lesson)
        assert lesson['state'] == 'partial'
        assert entries[str(data['p3'])]['status'] == 'excused'
        assert entries[str(data['p3'])]['missed_hours'] == 2
        assert entries[str(data['p1'])]['status'] is None
    actions = [log.action for log in session.query(AuditLog).all()]
    assert actions.count('attendance.excused_day_applied') == 3


def test_curator_correction_keeps_history_and_version_conflict(setup) -> None:
    client, data, _session, _snapshot_data = setup
    headers = _login(client, 's1@example.test')
    saved = _save(
        client, data, headers, [{'student_profile_id': str(data['p2']), 'status': 'unexcused'}]
    )
    assert saved.status_code == 200, saved.text
    stale = _save(client, data, headers, [], version=0)
    assert stale.status_code == 409
    assert stale.json()['error']['code'] == 'attendance_version_conflict'
    assert stale.json()['error']['details']['current_version'] == 1
    curator_headers = _login(client, 'curator@example.test')
    corrected = _save(client, data, curator_headers, [], version=1)
    assert corrected.status_code == 200, corrected.text
    lesson = _lesson(corrected.json(), 2)
    assert lesson['version'] == 2
    assert _entries(lesson)[str(data['p2'])]['status'] == 'present'
    history = client.get(
        f"/api/attendance/groups/{data['group1']}/lessons/2/history?date={DAY}"
    )
    assert history.status_code == 200, history.text
    changes = [
        item
        for item in history.json()
        if item['student_profile_id'] == str(data['p2'])
        and item['old_values']
        and item['old_values']['status'] == 'unexcused'
    ]
    assert len(changes) == 1
    assert changes[0]['new_values']['status'] == 'present'
    assert changes[0]['actor_name'] == 'Куратор'


def test_subject_snapshot_survives_schedule_change(setup) -> None:
    client, data, _session, snapshot = setup
    headers = _login(client, 's1@example.test')
    assert _save(client, data, headers, []).status_code == 200
    snapshot['days'][0]['response']['lessons'][0]['subject'] = 'Новый предмет после замены'
    body = client.get(_day_url(data)).json()
    assert _lesson(body, 2)['subject'] == 'Пр. Экономика организации'
    assert _lesson(body, 3)['subject'] == 'Пр. Экономика организации'


def test_permissions_scope_and_csrf(setup) -> None:
    client, data, _session, _snapshot_data = setup
    assert client.get(_day_url(data)).status_code == 401
    _login(client, 's1@example.test')
    no_csrf = client.put(
        f"/api/attendance/groups/{data['group1']}/lessons/2",
        json={'date': DAY, 'week': 'even', 'expected_version': 0, 'absent': []},
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()['error']['code'] == 'csrf_invalid'
    foreign = client.get(f"/api/attendance/groups/{data['group2']}/day?date={DAY}&week=even")
    assert foreign.status_code == 403
    _login(client, 'curator2@example.test')
    assert client.get(_day_url(data)).status_code == 403
    _login(client, 's2@example.test')
    assert client.get(_day_url(data)).status_code == 403
    head_headers = _login(client, 'head@example.test')
    assert client.get(_day_url(data)).status_code == 200
    assert _save(client, data, head_headers, []).status_code == 403
    _login(client, 'owner@example.test')
    unbound = client.get(f"/api/attendance/groups/{data['group2']}/day?date={DAY}&week=even")
    assert unbound.status_code == 400
    assert unbound.json()['error']['code'] == 'schedule_not_bound'


def test_starosta_permissions_are_checked_separately(setup) -> None:
    client, data, session, _snapshot_data = setup
    assignment = session.query(StarostaAssignment).one()
    assignment.can_mark_excused = False
    session.commit()
    headers = _login(client, 's1@example.test')
    excused = _save(
        client,
        data,
        headers,
        [{'student_profile_id': str(data['p3']), 'status': 'excused', 'comment': 'Справка'}],
    )
    assert excused.status_code == 403
    unexcused = _save(
        client, data, headers, [{'student_profile_id': str(data['p2']), 'status': 'unexcused'}]
    )
    assert unexcused.status_code == 200, unexcused.text
    assignment.can_mark_attendance = False
    session.commit()
    assert _save(client, data, headers, [], number=3).status_code == 403


def test_late_status_and_excel_export(setup) -> None:
    client, data, _session, _snapshot_data = setup
    headers = _login(client, 's1@example.test')
    saved = _save(
        client,
        data,
        headers,
        [
            {'student_profile_id': str(data['p2']), 'status': 'late'},
            {'student_profile_id': str(data['p3']), 'status': 'excused', 'comment': 'Справка'},
        ],
    )
    assert saved.status_code == 200, saved.text
    entries = _entries(_lesson(saved.json(), 2))
    assert entries[str(data['p2'])]['status'] == 'late'
    assert entries[str(data['p2'])]['missed_hours'] == 0
    exported = client.get(
        f"/api/attendance/groups/{data['group1']}/export?date_from={DAY}&date_to={DAY}"
    )
    assert exported.status_code == 200, exported.text
    assert 'spreadsheetml.sheet' in exported.headers['content-type']
    sheet = load_workbook(io.BytesIO(exported.content)).active
    assert sheet.cell(row=2, column=4).value == 'Пропусков всего'
    assert sheet.cell(row=2, column=5).value == 'из них по уважит.'
    assert sheet.cell(row=2, column=6).value == 'Опозданий'
    rows = {sheet.cell(row=row, column=2).value: row for row in range(3, 6)}
    assert sheet.cell(row=rows['Лапин Михаил'], column=3).value == '+'
    assert sheet.cell(row=rows['Петрова Анна'], column=3).value == 'ув'
    assert sheet.cell(row=rows['Петрова Анна'], column=4).value == 1
    assert sheet.cell(row=rows['Петрова Анна'], column=5).value == 1
    assert sheet.cell(row=rows['Сидоров Иван'], column=3).value == 'оп'
    assert sheet.cell(row=rows['Сидоров Иван'], column=4).value == 0
    assert sheet.cell(row=rows['Сидоров Иван'], column=6).value == 1
    assert 'Обозначения' in str(sheet.cell(row=7, column=1).value)


def test_cleared_mark_stays_unmarked_after_save(setup) -> None:
    client, data, _session, _snapshot_data = setup
    headers = _login(client, 's1@example.test')
    saved = _save(
        client,
        data,
        headers,
        [{'student_profile_id': str(data['p2']), 'status': 'late'}],
    )
    assert saved.status_code == 200, saved.text
    assert _entries(_lesson(saved.json(), 2))[str(data['p2'])]['status'] == 'late'

    cleared = client.put(
        f"/api/attendance/groups/{data['group1']}/lessons/2",
        json={
            'date': DAY,
            'week': 'even',
            'expected_version': 1,
            'absent': [],
            'present': [str(data['p1'])],
            'unmarked': [str(data['p2']), str(data['p3'])],
        },
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    lesson = _lesson(cleared.json(), 2)
    entries = _entries(lesson)
    assert lesson['state'] == 'partial'
    assert entries[str(data['p1'])]['status'] == 'present'
    assert entries[str(data['p2'])]['status'] is None
    assert entries[str(data['p3'])]['status'] is None

    history = client.get(
        f"/api/attendance/groups/{data['group1']}/lessons/2/history?date={DAY}"
    )
    assert history.status_code == 200, history.text
    cleared_changes = [
        item
        for item in history.json()
        if item['student_profile_id'] == str(data['p2'])
        and item['old_values']
        and item['old_values']['status'] == 'late'
        and item['new_values'] is None
    ]
    assert len(cleared_changes) == 1


def test_cancelled_lesson_and_bulk_marks(setup) -> None:
    client, data, _session, _snapshot_data = setup
    headers = _login(client, 's1@example.test')
    saved = _save(
        client,
        data,
        headers,
        [{'student_profile_id': str(data['p2']), 'status': 'unexcused'}],
    )
    assert saved.status_code == 200, saved.text

    cancelled = client.put(
        f"/api/attendance/groups/{data['group1']}/lessons/2",
        json={
            'date': DAY,
            'week': 'even',
            'expected_version': 1,
            'absent': [],
            'present': [],
            'unmarked': [],
            'cancelled': True,
        },
        headers=headers,
    )
    assert cancelled.status_code == 200, cancelled.text
    lesson = _lesson(cancelled.json(), 2)
    assert lesson['state'] == 'cancelled'
    assert lesson['is_cancelled'] is True
    assert all(entry['status'] is None for entry in lesson['entries'])
    assert cancelled.json()['unmarked_lesson_numbers'] == [3, 4]

    exported = client.get(
        f"/api/attendance/groups/{data['group1']}/export?date_from={DAY}&date_to={DAY}"
    )
    assert exported.status_code == 200, exported.text
    sheet = load_workbook(io.BytesIO(exported.content)).active
    assert sheet.cell(row=2, column=3).value == 'Пропусков всего'

    restored = client.put(
        f"/api/attendance/groups/{data['group1']}/lessons/2",
        json={
            'date': DAY,
            'week': 'even',
            'expected_version': 2,
            'absent': [],
            'present': [],
            'unmarked': [str(data['p1']), str(data['p2']), str(data['p3'])],
            'cancelled': False,
        },
        headers=headers,
    )
    assert restored.status_code == 200, restored.text
    lesson = _lesson(restored.json(), 2)
    assert lesson['state'] == 'unmarked'
    assert lesson['is_cancelled'] is False

    bulk_excused = client.put(
        f"/api/attendance/groups/{data['group1']}/lessons/2",
        json={
            'date': DAY,
            'week': 'even',
            'expected_version': 3,
            'absent': [
                {'student_profile_id': str(data[key]), 'status': 'excused', 'comment': 'Карантин'}
                for key in ('p1', 'p2', 'p3')
            ],
            'present': [],
            'unmarked': [],
        },
        headers=headers,
    )
    assert bulk_excused.status_code == 200, bulk_excused.text
    entries = _entries(_lesson(bulk_excused.json(), 2))
    assert all(entry['status'] == 'excused' for entry in entries.values())
    assert all(entry['comment'] == 'Карантин' for entry in entries.values())