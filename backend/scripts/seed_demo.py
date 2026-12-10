"""Демо-данные ClassMonitor без реальных персональных данных.

Повторный запуск обновляет те же аккаунты и назначения. В production — отказ.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db import get_session_factory  # noqa: E402
from app.models import (  # noqa: E402
    AttendanceEntry,
    AttendanceLesson,
    AttendanceStatus,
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

DEFAULT_PASSWORD = "demo-password"


def _one(session: Session, model, **filters):
    return session.query(model).filter_by(**filters).one_or_none()


def _ensure(session: Session, model, match: dict, values: dict | None = None):
    row = _one(session, model, **match) or model(**match)
    session.add(row)
    for key, value in (values or {}).items():
        setattr(row, key, value)
    session.flush()
    return row


def _membership(session: Session, group: Group, profile: StudentProfile) -> GroupMembership:
    active = _one(session, GroupMembership, student_profile_id=profile.id, ended_at=None)
    if active is not None and active.group_id == group.id:
        return active
    if active is not None:
        active.ended_at = datetime.now(UTC)
        session.flush()
    membership = GroupMembership(group_id=group.id, student_profile_id=profile.id)
    session.add(membership)
    session.flush()
    return membership


def _assignment(session: Session, model, match: dict, values: dict, conflicts: tuple[str, ...]):
    row = session.query(model).filter_by(revoked_at=None, **match).one_or_none()
    if row is None:
        for key in conflicts:
            others = session.query(model).filter_by(revoked_at=None, **{key: match[key]})
            for other in others.all():
                other.revoked_at = datetime.now(UTC)
        session.flush()
        row = model(**match)
        session.add(row)
    for key, value in values.items():
        setattr(row, key, value)
    session.flush()
    return row


def _ensure_new(session: Session, model, match: dict, values: dict):
    """Создать демо-запись, только если её ещё нет: правки пользователя не трогаем."""
    row = _one(session, model, **match)
    if row is None:
        row = model(**match, **values)
        session.add(row)
        session.flush()
    return row


def _seed_demo_activity(session: Session, group: Group, profiles: dict, curator_id) -> None:
    """Тестовые оценки и журнал посещаемости за 7–9 декабря 2026 года.

    День 10.12.2026 специально не трогаем: он остаётся для живой проверки
    отметок старосты по расписанию с заменами.
    """
    d7, d8, d9 = date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)
    lessons = [
        (d7, 1, "Экономика организации", "08.00-09.35"),
        (d7, 2, "Информационные технологии", "09.45-11.20"),
        (d7, 3, "Прикладная математика", "11.50-13.25"),
        (d8, 1, "Иностранный язык", "08.00-09.35"),
        (d8, 2, "Экономика организации", "09.45-11.20"),
        (d8, 3, "Информационные технологии", "11.50-13.25"),
        (d9, 1, "Прикладная математика", "08.00-09.35"),
        (d9, 2, "Экономика организации", "09.45-11.20"),
        (d9, 3, "Физическая культура", "11.50-13.25"),
    ]
    excused = AttendanceStatus.EXCUSED
    unexcused = AttendanceStatus.UNEXCUSED
    exceptions = {
        (d7, 2, "student"): (excused, "Справка (демо)"),
        (d8, 2, "student"): (unexcused, None),
        (d9, 1, "student"): (unexcused, None),
        (d7, 1, "excused"): (excused, "Справка (демо)"),
        (d7, 2, "excused"): (excused, "Справка (демо)"),
        (d8, 1, "excused"): (excused, "Семейные обстоятельства (демо)"),
        (d7, 1, "petrov"): (unexcused, None),
        (d7, 3, "petrov"): (unexcused, None),
        (d8, 3, "petrov"): (unexcused, None),
        (d9, 2, "petrov"): (unexcused, None),
        (d8, 1, "kuznetsov"): (unexcused, None),
        (d9, 3, "kuznetsov"): (unexcused, None),
        (d9, 2, "ivanova"): (excused, "Справка (демо)"),
        (d8, 3, "sidorova"): (excused, "Справка (демо)"),
        (d7, 1, "volkov"): (unexcused, None),
        (d7, 3, "volkov"): (unexcused, None),
        (d9, 2, "volkov"): (unexcused, None),
        (d8, 2, "sokolova"): (excused, "Справка (демо)"),
        (d9, 1, "lebedev"): (unexcused, None),
        (d8, 3, "morozova"): (excused, "Справка (демо)"),
        (d7, 2, "novikov"): (unexcused, None),
        (d9, 3, "novikov"): (unexcused, None),
        (d8, 1, "fedorova"): (excused, "Справка (демо)"),
        (d7, 1, "grigoriev"): (unexcused, None),
        (d7, 2, "grigoriev"): (unexcused, None),
        (d8, 2, "grigoriev"): (unexcused, None),
        (d9, 1, "tikhonova"): (excused, "Справка (демо)"),
    }
    for day, number, subject, lesson_time in lessons:
        lesson = _ensure_new(
            session,
            AttendanceLesson,
            {"group_id": group.id, "date": day, "lesson_number": number},
            {
                "week_parity": "even",
                "display_number": str(number),
                "subject": subject,
                "lesson_time": lesson_time,
                "hours": 2,
                "schedule_type": "regular",
                "schedule_source": "demo",
                "marked_by_user_id": curator_id,
            },
        )
        for key, profile in profiles.items():
            if key == "foreign":
                continue
            status, comment = exceptions.get((day, number, key), (AttendanceStatus.PRESENT, None))
            _ensure_new(
                session,
                AttendanceEntry,
                {"lesson_id": lesson.id, "student_profile_id": profile.id},
                {
                    "status": status,
                    "comment": comment,
                    "missed_hours": 0
                    if status in (AttendanceStatus.PRESENT, AttendanceStatus.LATE)
                    else 2,
                },
            )
    grades = [
        ("starosta", "Экономика организации", d7, 5, "Семинар (демо)"),
        ("starosta", "Информационные технологии", d8, 5, "Лабораторная работа (демо)"),
        ("starosta", "Прикладная математика", d9, 4, None),
        ("starosta", "Иностранный язык", d8, 5, None),
        ("student", "Экономика организации", d7, 4, "Семинар (демо)"),
        ("student", "Информационные технологии", d8, 5, "Лабораторная работа (демо)"),
        ("student", "Прикладная математика", d9, 3, "Контрольная работа (демо)"),
        ("excused", "Экономика организации", d7, 4, None),
        ("excused", "Информационные технологии", d8, 4, "Лабораторная работа (демо)"),
        ("excused", "Иностранный язык", d8, 4, None),
        ("ivanova", "Экономика организации", d7, 5, "Семинар (демо)"),
        ("ivanova", "Информационные технологии", d8, 5, None),
        ("ivanova", "Прикладная математика", d9, 5, "Контрольная работа (демо)"),
        ("ivanova", "Иностранный язык", d8, 5, None),
        ("petrov", "Экономика организации", d7, 3, "Семинар (демо)"),
        ("petrov", "Информационные технологии", d8, 3, None),
        ("petrov", "Прикладная математика", d9, 2, "Контрольная работа (демо)"),
        ("sidorova", "Экономика организации", d7, 5, None),
        ("sidorova", "Информационные технологии", d8, 5, "Лабораторная работа (демо)"),
        ("sidorova", "Прикладная математика", d9, 4, None),
        ("sidorova", "Физическая культура", d9, 5, "Нормативы (демо)"),
        ("kuznetsov", "Экономика организации", d7, 3, None),
        ("kuznetsov", "Информационные технологии", d8, 4, "Лабораторная работа (демо)"),
        ("kuznetsov", "Прикладная математика", d9, 3, "Контрольная работа (демо)"),
        ("smirnova", "Экономика организации", d7, 4, "Семинар (демо)"),
        ("smirnova", "Информационные технологии", d8, 5, None),
        ("smirnova", "Прикладная математика", d9, 4, None),
        ("smirnova", "Иностранный язык", d8, 5, None),
        ("volkov", "Экономика организации", d7, 2, "Семинар (демо)"),
        ("volkov", "Информационные технологии", d8, 3, None),
        ("volkov", "Прикладная математика", d9, 2, "Контрольная работа (демо)"),
        ("sokolova", "Экономика организации", d7, 5, None),
        ("sokolova", "Информационные технологии", d8, 5, "Лабораторная работа (демо)"),
        ("sokolova", "Прикладная математика", d9, 4, None),
        ("lebedev", "Экономика организации", d7, 4, None),
        ("lebedev", "Информационные технологии", d8, 3, None),
        ("lebedev", "Прикладная математика", d9, 4, "Контрольная работа (демо)"),
        ("morozova", "Экономика организации", d7, 5, "Семинар (демо)"),
        ("morozova", "Иностранный язык", d8, 5, None),
        ("morozova", "Физическая культура", d9, 5, "Нормативы (демо)"),
        ("novikov", "Экономика организации", d7, 3, None),
        ("novikov", "Информационные технологии", d8, 2, "Лабораторная работа (демо)"),
        ("novikov", "Прикладная математика", d9, 3, None),
        ("fedorova", "Экономика организации", d7, 4, None),
        ("fedorova", "Информационные технологии", d8, 5, None),
        ("fedorova", "Иностранный язык", d8, 4, None),
        ("grigoriev", "Экономика организации", d7, 2, "Семинар (демо)"),
        ("grigoriev", "Информационные технологии", d8, 2, None),
        ("grigoriev", "Прикладная математика", d9, 3, "Контрольная работа (демо)"),
        ("tikhonova", "Экономика организации", d7, 5, None),
        ("tikhonova", "Информационные технологии", d8, 5, "Лабораторная работа (демо)"),
        ("tikhonova", "Прикладная математика", d9, 5, None),
    ]
    for key, subject, day, value, comment in grades:
        _ensure_new(
            session,
            Grade,
            {
                "group_id": group.id,
                "student_profile_id": profiles[key].id,
                "subject": subject,
                "date": day,
            },
            {"value": value, "comment": comment, "created_by_user_id": curator_id},
        )


def seed_demo(session: Session, password: str = DEFAULT_PASSWORD) -> dict:
    dept = _ensure(session, Department, {"code": "DEMO"}, {"name": "Демо-отделение"})
    other_dept = _ensure(session, Department, {"code": "DEMO2"}, {"name": "Демо-отделение 2"})
    group = _one(session, Group, name="Ф-202 (демо)") or _one(session, Group, schedule_name="Ф-202")
    if group is None:
        group = Group(department_id=dept.id, name="Ф-202 (демо)", schedule_name="Ф-202")
        session.add(group)
        session.flush()
    other_group = _ensure(
        session,
        Group,
        {"name": "М-101 (демо)"},
        {"department_id": other_dept.id, "schedule_name": None},
    )
    names = [
        ("starosta", "Старостин"),
        ("student", "Студентов"),
        ("excused", "Пропусков"),
        ("foreign", "Чужой"),
    ]
    profiles = {
        key: _ensure(session, StudentProfile, {"last_name": last, "first_name": "Демо"})
        for key, last in names
    }
    extra_names = [
        ("ivanova", "Иванова", "Анна", "Сергеевна"),
        ("petrov", "Петров", "Михаил", "Андреевич"),
        ("sidorova", "Сидорова", "Мария", "Игоревна"),
        ("kuznetsov", "Кузнецов", "Артём", "Дмитриевич"),
        ("smirnova", "Смирнова", "Екатерина", "Олеговна"),
        ("volkov", "Волков", "Дмитрий", "Сергеевич"),
        ("sokolova", "Соколова", "Ольга", "Владимировна"),
        ("lebedev", "Лебедев", "Никита", "Олегович"),
        ("morozova", "Морозова", "Полина", "Андреевна"),
        ("novikov", "Новиков", "Сергей", "Игоревич"),
        ("fedorova", "Федорова", "Дарья", "Александровна"),
        ("grigoriev", "Григорьев", "Илья", "Павлович"),
        ("tikhonova", "Тихонова", "Алина", "Дмитриевна"),
    ]
    for key, last, first, middle in extra_names:
        profiles[key] = _ensure(
            session,
            StudentProfile,
            {"last_name": last, "first_name": first},
            {"middle_name": middle},
        )
    membership = _membership(session, group, profiles["starosta"])
    _membership(session, group, profiles["student"])
    _membership(session, group, profiles["excused"])
    for key, _last, _first, _middle in extra_names:
        _membership(session, group, profiles[key])
    _membership(session, other_group, profiles["foreign"])
    accounts = [
        ("owner@example.test", "owner", "Демо-владелец", UserRole.OWNER, None),
        ("head@example.test", "head", "Демо-заведующий", UserRole.DEPARTMENT_HEAD, None),
        ("curator@example.test", "curator", "Демо-куратор", UserRole.CURATOR, None),
        ("starosta@example.test", "starosta", "Старостин Демо", UserRole.STUDENT, "starosta"),
        ("student@example.test", "student", "Студентов Демо", UserRole.STUDENT, "student"),
        ("foreign@example.test", "foreign", "Чужой Демо", UserRole.STUDENT, "foreign"),
    ]
    users = {}
    for email, username, name, role, profile_key in accounts:
        users[email] = _ensure(
            session,
            User,
            {"email": email},
            {
                "username": username,
                "full_name": name,
                "role": role,
                "password_hash": hash_password(password),
                "is_blocked": False,
                "blocked_at": None,
                "student_profile_id": profiles[profile_key].id if profile_key else None,
            },
        )
    owner_id = users["owner@example.test"].id
    _assignment(
        session,
        DepartmentHeadAssignment,
        {"department_id": dept.id, "user_id": users["head@example.test"].id},
        {"assigned_by_user_id": owner_id},
        ("department_id", "user_id"),
    )
    _assignment(
        session,
        CuratorAssignment,
        {"group_id": group.id, "user_id": users["curator@example.test"].id},
        {"assigned_by_user_id": owner_id},
        ("group_id",),
    )
    _assignment(
        session,
        StarostaAssignment,
        {"group_id": group.id, "student_profile_id": profiles["starosta"].id},
        {
            "membership_id": membership.id,
            "assigned_by_user_id": owner_id,
            "can_mark_attendance": True,
            "can_mark_excused": True,
            "can_manage_grades": True,
        },
        ("group_id", "student_profile_id"),
    )
    _seed_demo_activity(session, group, profiles, users["curator@example.test"].id)
    session.commit()
    return {
        "department_id": str(dept.id),
        "group_id": str(group.id),
        "other_group_id": str(other_group.id),
        "starosta_profile_id": str(profiles["starosta"].id),
        "student_profile_id": str(profiles["student"].id),
        "excused_profile_id": str(profiles["excused"].id),
        "foreign_profile_id": str(profiles["foreign"].id),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Создать демо-данные ClassMonitor.")
    parser.add_argument(
        "--password",
        default=os.environ.get("RADAR_DEMO_PASSWORD", DEFAULT_PASSWORD),
        help="Пароль демо-аккаунтов (по умолчанию demo-password).",
    )
    args = parser.parse_args()
    if get_settings().is_production:
        print("Демо-данные нельзя создавать в production.")
        return 2
    if len(args.password) < 8:
        print("Пароль демо-аккаунтов должен быть не короче 8 символов.")
        return 2
    session = get_session_factory()()
    try:
        result = seed_demo(session, args.password)
    finally:
        session.close()
    print("Демо-данные готовы:", result)
    print("Логины: owner/head/curator/starosta/student/foreign (email: <логин>@example.test)")
    print(f"Пароль демо-аккаунтов: {args.password}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
