from __future__ import annotations

import uuid
from datetime import date as date_type

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..core.auth import (
    accessible_department_ids,
    assert_group_access,
    get_current_user,
    get_db_session,
)
from ..core.errors import ApiError
from ..models import (
    AttendanceEntry,
    AttendanceLesson,
    AttendanceStatus,
    Department,
    Grade,
    Group,
    StudentProfile,
    User,
    UserRole,
)
from .student_cards import (
    _check_period,
    _clean_subject,
    _empty_totals,
    _filters_out,
    _is_group_curator,
    _members,
)

router = APIRouter(tags=['analytics'])

FORMULAS = {
    'attendance_rate': 'present_count / marked_entries * 100, null when marked_entries = 0',
    'average': 'sum(grade values) / grades_count, null when grades_count = 0',
    'missed_hours': 'sum of missed_hours split by excused and unexcused status',
    'period': 'date_from and date_to are inclusive; subject match is case-insensitive',
    'group_hours_per_student': 'group missed hours / current student_count',
}


def _thresholds(
    unexcused_hours: float,
    total_missed_hours: float,
    attendance_rate: float,
    average_grade: float,
) -> dict:
    return {
        'unexcused_hours': unexcused_hours,
        'total_missed_hours': total_missed_hours,
        'attendance_rate': attendance_rate,
        'average_grade': average_grade,
    }


def _attendance_rows(
    db: Session,
    group_ids: list[uuid.UUID],
    member_ids: set[uuid.UUID],
    date_from: date_type | None,
    date_to: date_type | None,
    subject: str | None,
) -> list[tuple[AttendanceEntry, AttendanceLesson]]:
    if not group_ids or not member_ids:
        return []
    query = (
        db.query(AttendanceEntry, AttendanceLesson)
        .join(AttendanceLesson, AttendanceEntry.lesson_id == AttendanceLesson.id)
        .filter(
            AttendanceLesson.group_id.in_(group_ids),
            AttendanceLesson.is_cancelled.is_(False),
            AttendanceEntry.student_profile_id.in_(member_ids),
        )
    )
    if date_from is not None:
        query = query.filter(AttendanceLesson.date >= date_from)
    if date_to is not None:
        query = query.filter(AttendanceLesson.date <= date_to)
    rows = [
        (entry, lesson)
        for entry, lesson in query.order_by(
            AttendanceLesson.date, AttendanceLesson.lesson_number
        ).all()
    ]
    if subject is not None:
        rows = [
            (entry, lesson)
            for entry, lesson in rows
            if lesson.subject.casefold() == subject.casefold()
        ]
    return rows


def _grade_rows(
    db: Session,
    group_ids: list[uuid.UUID],
    member_ids: set[uuid.UUID],
    date_from: date_type | None,
    date_to: date_type | None,
    subject: str | None,
) -> list[Grade]:
    if not group_ids or not member_ids:
        return []
    query = db.query(Grade).filter(
        Grade.group_id.in_(group_ids),
        Grade.student_profile_id.in_(member_ids),
    )
    if date_from is not None:
        query = query.filter(Grade.date >= date_from)
    if date_to is not None:
        query = query.filter(Grade.date <= date_to)
    rows = query.order_by(Grade.date, Grade.created_at).all()
    if subject is not None:
        rows = [grade for grade in rows if grade.subject.casefold() == subject.casefold()]
    return rows


def _metrics(rows: list[tuple[AttendanceEntry, AttendanceLesson]], grades: list[Grade]) -> dict:
    totals = _empty_totals()
    for entry, _lesson in rows:
        if entry.status == AttendanceStatus.EXCUSED:
            totals['excused_hours'] += entry.missed_hours
            totals['excused_count'] += 1
        elif entry.status == AttendanceStatus.UNEXCUSED:
            totals['unexcused_hours'] += entry.missed_hours
            totals['unexcused_count'] += 1
        elif entry.status == AttendanceStatus.PRESENT:
            totals['present_count'] += 1
        elif entry.status == AttendanceStatus.LATE:
            totals['late_count'] += 1
            totals['present_count'] += 1
        totals['marked_entries'] += 1
    totals['total_missed_hours'] = totals['excused_hours'] + totals['unexcused_hours']
    marked = totals['marked_entries']
    return {
        'totals': totals,
        'absences_count': totals['excused_count'] + totals['unexcused_count'],
        'attendance_rate': (
            round(totals['present_count'] / marked * 100, 2) if marked else None
        ),
        'average': (
            round(sum(grade.value for grade in grades) / len(grades), 2) if grades else None
        ),
        'grades_count': len(grades),
    }


def _fmt(value: float) -> str:
    return f'{value:g}'


def _signal(metric: str, value: float, threshold: float, operator: str, reason: str) -> dict:
    return {
        'type': metric,
        'metric': metric,
        'value': value,
        'threshold': threshold,
        'operator': operator,
        'reason': reason,
    }


def _signals(metrics: dict, thresholds: dict, student_count: int | None = None) -> list[dict]:
    """Объяснимые сигналы; для агрегата часы нормируются на одного студента."""
    totals = metrics['totals']
    divisor = student_count if student_count else 1
    suffix = '_per_student' if student_count is not None else ''
    per_student = ' на студента' if student_count is not None else ''
    signals: list[dict] = []
    unexcused = (
        round(totals['unexcused_hours'] / divisor, 2)
        if student_count
        else totals['unexcused_hours']
    )
    if student_count is None or student_count > 0:
        if unexcused >= thresholds['unexcused_hours']:
            signals.append(_signal(
                f'unexcused_hours{suffix}', unexcused, thresholds['unexcused_hours'], '>=',
                f"Неуважительные пропуски: {_fmt(unexcused)} ч{per_student} "
                f"при пороге {_fmt(thresholds['unexcused_hours'])} ч.",
            ))
        total = (
            round(totals['total_missed_hours'] / divisor, 2)
            if student_count
            else totals['total_missed_hours']
        )
        if total >= thresholds['total_missed_hours']:
            signals.append(_signal(
                f'total_missed_hours{suffix}', total, thresholds['total_missed_hours'], '>=',
                f"Все пропуски: {_fmt(total)} ч{per_student} "
                f"при пороге {_fmt(thresholds['total_missed_hours'])} ч.",
            ))
    rate = metrics['attendance_rate']
    if rate is not None and rate < thresholds['attendance_rate']:
        signals.append(_signal(
            'attendance_rate', rate, thresholds['attendance_rate'], '<',
            f"Посещаемость {_fmt(rate)}% ниже порога {_fmt(thresholds['attendance_rate'])}% "
            f"({totals['present_count']} из {totals['marked_entries']} отмеченных записей).",
        ))
    average = metrics['average']
    if average is not None and average < thresholds['average_grade']:
        signals.append(_signal(
            'average_grade', average, thresholds['average_grade'], '<',
            f"Средний балл {_fmt(average)} ниже порога {_fmt(thresholds['average_grade'])} "
            f"по {metrics['grades_count']} оценкам.",
        ))
    return signals


def _dynamics(
    rows: list[tuple[AttendanceEntry, AttendanceLesson]], grades: list[Grade]
) -> list[dict]:
    dates = sorted({lesson.date for _entry, lesson in rows} | {grade.date for grade in grades})
    result = []
    for day in dates:
        day_rows = [(entry, lesson) for entry, lesson in rows if lesson.date == day]
        day_grades = [grade for grade in grades if grade.date == day]
        result.append({'date': day.isoformat(), **_metrics(day_rows, day_grades)})
    return result


def _subjects(
    rows: list[tuple[AttendanceEntry, AttendanceLesson]], grades: list[Grade]
) -> list[dict]:
    buckets: dict[str, dict] = {}
    for entry, lesson in rows:
        bucket = buckets.setdefault(
            lesson.subject.casefold(), {'subject': lesson.subject, 'rows': [], 'grades': []}
        )
        bucket['rows'].append((entry, lesson))
    for grade in grades:
        bucket = buckets.setdefault(
            grade.subject.casefold(), {'subject': grade.subject, 'rows': [], 'grades': []}
        )
        bucket['grades'].append(grade)
    result = [
        {'subject': bucket['subject'], **_metrics(bucket['rows'], bucket['grades'])}
        for bucket in buckets.values()
    ]
    return sorted(
        result,
        key=lambda item: (-item['totals']['total_missed_hours'], item['subject'].casefold()),
    )


def _student_rows(
    members: list[StudentProfile],
    rows: list[tuple[AttendanceEntry, AttendanceLesson]],
    grades: list[Grade],
    thresholds: dict,
) -> list[dict]:
    result = []
    for member in members:
        member_rows = [(e, lesson) for e, lesson in rows if e.student_profile_id == member.id]
        member_grades = [grade for grade in grades if grade.student_profile_id == member.id]
        metrics = _metrics(member_rows, member_grades)
        result.append({
            'student': {'id': member.id, 'full_name': member.full_name},
            **metrics,
            'signals': _signals(metrics, thresholds),
        })
    return sorted(
        result,
        key=lambda item: (
            -len(item['signals']),
            -item['totals']['unexcused_hours'],
            item['student']['full_name'],
        ),
    )


@router.get('/analytics/groups/{group_id}')
def group_analytics(
    group_id: uuid.UUID,
    date_from: date_type | None = Query(default=None),
    date_to: date_type | None = Query(default=None),
    subject: str | None = Query(default=None, max_length=500),
    unexcused_hours_threshold: float = Query(default=8, ge=0),
    total_missed_hours_threshold: float = Query(default=16, ge=0),
    attendance_rate_threshold: float = Query(default=80, ge=0, le=100),
    average_grade_threshold: float = Query(default=3, ge=0, le=5),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    group = assert_group_access(db, user, group_id)
    if user.role != UserRole.OWNER and not _is_group_curator(db, user, group_id):
        raise ApiError(
            status_code=403, code='forbidden', message='Нет доступа к аналитике этой группы.'
        )
    subject = _clean_subject(subject)
    _check_period(date_from, date_to)
    thresholds = _thresholds(
        unexcused_hours_threshold,
        total_missed_hours_threshold,
        attendance_rate_threshold,
        average_grade_threshold,
    )
    members = _members(db, group.id)
    member_ids = {member.id for member in members}
    rows = _attendance_rows(db, [group.id], member_ids, date_from, date_to, subject)
    grades = _grade_rows(db, [group.id], member_ids, date_from, date_to, subject)
    summary = _metrics(rows, grades)
    students = _student_rows(members, rows, grades, thresholds)
    return {
        'group': {'id': group.id, 'name': group.name, 'department_id': group.department_id},
        'filters': _filters_out(date_from, date_to, subject),
        'thresholds': thresholds,
        'formulas': FORMULAS,
        'student_count': len(members),
        'summary': {**summary, 'signals': _signals(summary, thresholds, len(members))},
        'dynamics': _dynamics(rows, grades),
        'subjects': _subjects(rows, grades),
        'students': students,
        'students_with_signals': sum(1 for item in students if item['signals']),
    }


@router.get('/analytics/departments/{department_id}')
def department_analytics(
    department_id: uuid.UUID,
    date_from: date_type | None = Query(default=None),
    date_to: date_type | None = Query(default=None),
    subject: str | None = Query(default=None, max_length=500),
    unexcused_hours_threshold: float = Query(default=8, ge=0),
    total_missed_hours_threshold: float = Query(default=16, ge=0),
    attendance_rate_threshold: float = Query(default=80, ge=0, le=100),
    average_grade_threshold: float = Query(default=3, ge=0, le=5),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    dept = db.get(Department, department_id)
    if dept is None:
        raise ApiError(status_code=404, code='not_found', message='Отделение не найдено.')
    if dept.id not in accessible_department_ids(db, user):
        raise ApiError(
            status_code=403, code='forbidden', message='Нет доступа к этому отделению.'
        )
    if user.role not in (UserRole.OWNER, UserRole.DEPARTMENT_HEAD):
        raise ApiError(
            status_code=403, code='forbidden', message='Нет доступа к аналитике отделения.'
        )
    subject = _clean_subject(subject)
    _check_period(date_from, date_to)
    thresholds = _thresholds(
        unexcused_hours_threshold,
        total_missed_hours_threshold,
        attendance_rate_threshold,
        average_grade_threshold,
    )
    groups = db.query(Group).filter_by(department_id=dept.id).order_by(Group.name).all()
    members_by_group = {group.id: _members(db, group.id) for group in groups}
    all_members = [member for members in members_by_group.values() for member in members]
    member_ids = {member.id for member in all_members}
    group_ids = [group.id for group in groups]
    rows = _attendance_rows(db, group_ids, member_ids, date_from, date_to, subject)
    grades = _grade_rows(db, group_ids, member_ids, date_from, date_to, subject)
    summary = _metrics(rows, grades)
    group_rows = []
    for group in groups:
        members = members_by_group[group.id]
        group_member_ids = {member.id for member in members}
        group_attendance = [
            (entry, lesson)
            for entry, lesson in rows
            if lesson.group_id == group.id and entry.student_profile_id in group_member_ids
        ]
        group_grades = [
            grade
            for grade in grades
            if grade.group_id == group.id and grade.student_profile_id in group_member_ids
        ]
        metrics = _metrics(group_attendance, group_grades)
        group_rows.append({
            'group': {'id': group.id, 'name': group.name},
            'student_count': len(members),
            **metrics,
            'signals': _signals(metrics, thresholds, len(members)),
        })
    return {
        'department': {'id': dept.id, 'name': dept.name, 'code': dept.code},
        'filters': _filters_out(date_from, date_to, subject),
        'thresholds': thresholds,
        'formulas': FORMULAS,
        'student_count': len(all_members),
        'summary': {**summary, 'signals': _signals(summary, thresholds, len(all_members))},
        'dynamics': _dynamics(rows, grades),
        'subjects': _subjects(rows, grades),
        'groups': group_rows,
    }