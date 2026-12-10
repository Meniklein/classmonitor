from __future__ import annotations

import uuid
from datetime import date as date_type

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..core.auth import (
    accessible_department_ids,
    active_starosta_assignment,
    assert_group_access,
    get_current_user,
    get_db_session,
    profile_group_ids,
)
from ..core.errors import ApiError
from ..models import (
    AttendanceEntry,
    AttendanceLesson,
    AttendanceStatus,
    CuratorAssignment,
    Department,
    Grade,
    Group,
    GroupMembership,
    StudentProfile,
    User,
    UserRole,
)

router = APIRouter(tags=['student-cards'])


def _empty_totals() -> dict:
    return {
        'excused_hours': 0,
        'unexcused_hours': 0,
        'total_missed_hours': 0,
        'excused_count': 0,
        'unexcused_count': 0,
        'late_count': 0,
        'present_count': 0,
        'marked_entries': 0,
    }


def _clean_subject(raw: str | None) -> str | None:
    if raw is None:
        return None
    subject = raw.strip()
    return subject or None


def _check_period(date_from: date_type | None, date_to: date_type | None) -> None:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise ApiError(
            status_code=400, code='bad_request', message='Начало периода позже его конца.'
        )


def _filters_out(
    date_from: date_type | None, date_to: date_type | None, subject: str | None
) -> dict:
    return {
        'date_from': date_from.isoformat() if date_from else None,
        'date_to': date_to.isoformat() if date_to else None,
        'subject': subject,
    }


def _is_group_curator(db: Session, user: User, group_id: uuid.UUID) -> bool:
    if user.role != UserRole.CURATOR:
        return False
    return (
        db.query(CuratorAssignment)
        .filter_by(group_id=group_id, user_id=user.id, revoked_at=None)
        .one_or_none()
        is not None
    )


def _can_view_card(db: Session, user: User, profile_id: uuid.UUID) -> bool:
    if user.role == UserRole.OWNER:
        return True
    if user.student_profile_id == profile_id:
        return True
    if user.role == UserRole.CURATOR:
        return any(
            _is_group_curator(db, user, group_id)
            for group_id in profile_group_ids(db, profile_id)
        )
    if user.role == UserRole.STUDENT:
        assignment = active_starosta_assignment(db, user)
        return (
            assignment is not None
            and assignment.can_manage_grades
            and assignment.group_id in profile_group_ids(db, profile_id)
        )
    return False


def _assert_can_view_card(
    db: Session, user: User, profile_id: uuid.UUID
) -> StudentProfile:
    profile = db.get(StudentProfile, profile_id)
    if profile is None:
        raise ApiError(
            status_code=404, code='not_found', message='Карточка студента не найдена.'
        )
    if not _can_view_card(db, user, profile_id):
        raise ApiError(
            status_code=403, code='forbidden', message='Нет доступа к этой карточке.'
        )
    return profile


def _members(db: Session, group_id: uuid.UUID) -> list[StudentProfile]:
    return (
        db.query(StudentProfile)
        .join(GroupMembership, GroupMembership.student_profile_id == StudentProfile.id)
        .filter(GroupMembership.group_id == group_id, GroupMembership.ended_at.is_(None))
        .order_by(StudentProfile.last_name, StudentProfile.first_name)
        .all()
    )


def _attendance_rows(
    db: Session,
    profile_id: uuid.UUID,
    date_from: date_type | None,
    date_to: date_type | None,
    subject: str | None,
) -> list[tuple[AttendanceEntry, AttendanceLesson]]:
    query = (
        db.query(AttendanceEntry, AttendanceLesson)
        .join(AttendanceLesson, AttendanceEntry.lesson_id == AttendanceLesson.id)
        .filter(
            AttendanceEntry.student_profile_id == profile_id,
            AttendanceLesson.is_cancelled.is_(False),
        )
    )
    if date_from is not None:
        query = query.filter(AttendanceLesson.date >= date_from)
    if date_to is not None:
        query = query.filter(AttendanceLesson.date <= date_to)
    rows = [
        (entry, lesson)
        for entry, lesson in query.order_by(
            AttendanceLesson.date.desc(), AttendanceLesson.lesson_number.desc()
        ).all()
    ]
    if subject is not None:
        # casefold в Python: lower() в SQLite не понижает регистр кириллицы.
        rows = [
            (entry, lesson)
            for entry, lesson in rows
            if lesson.subject.casefold() == subject.casefold()
        ]
    return rows


def _grade_rows(
    db: Session,
    profile_id: uuid.UUID,
    date_from: date_type | None,
    date_to: date_type | None,
    subject: str | None,
) -> list[Grade]:
    query = db.query(Grade).filter_by(student_profile_id=profile_id)
    if date_from is not None:
        query = query.filter(Grade.date >= date_from)
    if date_to is not None:
        query = query.filter(Grade.date <= date_to)
    rows = query.order_by(Grade.date.desc(), Grade.created_at.desc()).all()
    if subject is not None:
        rows = [grade for grade in rows if grade.subject.casefold() == subject.casefold()]
    return rows


def _average(grades: list[Grade]) -> float | None:
    if not grades:
        return None
    return round(sum(grade.value for grade in grades) / len(grades), 2)


def _grade_out(grade: Grade) -> dict:
    return {
        'id': grade.id,
        'group_id': grade.group_id,
        'student_profile_id': grade.student_profile_id,
        'subject': grade.subject,
        'date': grade.date.isoformat(),
        'value': grade.value,
        'comment': grade.comment,
        'created_by_name': grade.created_by.full_name if grade.created_by else None,
    }


def _student_summary(
    db: Session,
    profile_id: uuid.UUID,
    date_from: date_type | None,
    date_to: date_type | None,
    subject: str | None,
) -> dict:
    rows = _attendance_rows(db, profile_id, date_from, date_to, subject)
    grades = _grade_rows(db, profile_id, date_from, date_to, subject)
    totals = _empty_totals()
    absences: list[dict] = []
    for entry, lesson in rows:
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
        if entry.status not in (AttendanceStatus.PRESENT, AttendanceStatus.LATE):
            absences.append(
                {
                    'date': lesson.date.isoformat(),
                    'lesson_number': lesson.lesson_number,
                    'subject': lesson.subject,
                    'status': entry.status.value,
                    'comment': entry.comment,
                    'missed_hours': entry.missed_hours,
                }
            )
    totals['total_missed_hours'] = totals['excused_hours'] + totals['unexcused_hours']
    subjects = sorted(
        {grade.subject for grade in grades}
        | {lesson.subject for _entry, lesson in rows}
    )
    return {
        'totals': totals,
        'absences': absences,
        'grades': [_grade_out(grade) for grade in grades],
        'average': _average(grades),
        'grades_count': len(grades),
        'subjects': subjects,
    }


def _card_out(
    db: Session,
    profile: StudentProfile,
    date_from: date_type | None,
    date_to: date_type | None,
    subject: str | None,
) -> dict:
    summary = _student_summary(db, profile.id, date_from, date_to, subject)
    groups = (
        db.query(Group)
        .join(GroupMembership, GroupMembership.group_id == Group.id)
        .filter(
            GroupMembership.student_profile_id == profile.id,
            GroupMembership.ended_at.is_(None),
        )
        .order_by(Group.name)
        .all()
    )
    return {
        'student': {'id': profile.id, 'full_name': profile.full_name},
        'groups': [{'id': group.id, 'name': group.name} for group in groups],
        'filters': _filters_out(date_from, date_to, subject),
        **summary,
    }


def _empty_card(
    date_from: date_type | None, date_to: date_type | None, subject: str | None
) -> dict:
    return {
        'student': None,
        'groups': [],
        'filters': _filters_out(date_from, date_to, subject),
        'totals': _empty_totals(),
        'absences': [],
        'grades': [],
        'average': None,
        'grades_count': 0,
        'subjects': [],
    }


@router.get('/cards/me')
def get_my_card(
    date_from: date_type | None = Query(default=None),
    date_to: date_type | None = Query(default=None),
    subject: str | None = Query(default=None, max_length=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    subject = _clean_subject(subject)
    _check_period(date_from, date_to)
    if user.student_profile_id is None:
        return _empty_card(date_from, date_to, subject)
    profile = db.get(StudentProfile, user.student_profile_id)
    if profile is None:
        return _empty_card(date_from, date_to, subject)
    return _card_out(db, profile, date_from, date_to, subject)


@router.get('/cards/groups/{group_id}')
def list_group_cards(
    group_id: uuid.UUID,
    date_from: date_type | None = Query(default=None),
    date_to: date_type | None = Query(default=None),
    subject: str | None = Query(default=None, max_length=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    group = assert_group_access(db, user, group_id)
    if user.role != UserRole.OWNER and not _is_group_curator(db, user, group_id):
        raise ApiError(
            status_code=403, code='forbidden', message='Нет доступа к списку карточек группы.'
        )
    subject = _clean_subject(subject)
    _check_period(date_from, date_to)
    students = []
    for member in _members(db, group.id):
        summary = _student_summary(db, member.id, date_from, date_to, subject)
        students.append(
            {
                'student': {'id': member.id, 'full_name': member.full_name},
                'totals': summary['totals'],
                'average': summary['average'],
                'grades_count': summary['grades_count'],
                'absences_count': len(summary['absences']),
            }
        )
    return {
        'group': {'id': group.id, 'name': group.name, 'department_id': group.department_id},
        'filters': _filters_out(date_from, date_to, subject),
        'students': students,
    }


@router.get('/cards/students/{profile_id}')
def get_student_card(
    profile_id: uuid.UUID,
    date_from: date_type | None = Query(default=None),
    date_to: date_type | None = Query(default=None),
    subject: str | None = Query(default=None, max_length=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    subject = _clean_subject(subject)
    _check_period(date_from, date_to)
    profile = _assert_can_view_card(db, user, profile_id)
    return _card_out(db, profile, date_from, date_to, subject)


@router.get('/cards/departments/{department_id}')
def get_department_summary(
    department_id: uuid.UUID,
    date_from: date_type | None = Query(default=None),
    date_to: date_type | None = Query(default=None),
    subject: str | None = Query(default=None, max_length=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    dept = db.get(Department, department_id)
    if dept is None:
        raise ApiError(
            status_code=404, code='not_found', message='Отделение не найдено.'
        )
    if dept.id not in accessible_department_ids(db, user):
        raise ApiError(
            status_code=403, code='forbidden', message='Нет доступа к этому отделению.'
        )
    if user.role not in (UserRole.OWNER, UserRole.DEPARTMENT_HEAD):
        raise ApiError(
            status_code=403, code='forbidden', message='Нет доступа к сводке отделения.'
        )
    subject = _clean_subject(subject)
    _check_period(date_from, date_to)
    groups = (
        db.query(Group).filter_by(department_id=dept.id).order_by(Group.name).all()
    )
    group_rows = []
    dept_totals = _empty_totals()
    all_values: list[float] = []
    student_count = 0
    for group in groups:
        members = _members(db, group.id)
        student_count += len(members)
        group_totals = _empty_totals()
        values: list[float] = []
        subjects: set[str] = set()
        for member in members:
            summary = _student_summary(db, member.id, date_from, date_to, subject)
            for key in group_totals:
                group_totals[key] += summary['totals'][key]
            values.extend([item['value'] for item in summary['grades']])
            subjects.update(summary['subjects'])
        all_values.extend(values)
        for key in dept_totals:
            dept_totals[key] += group_totals[key]
        group_rows.append(
            {
                'group': {'id': group.id, 'name': group.name},
                'student_count': len(members),
                'totals': group_totals,
                'average': round(sum(values) / len(values), 2) if values else None,
                'grades_count': len(values),
                'subjects': sorted(subjects),
            }
        )
    return {
        'department': {'id': dept.id, 'name': dept.name, 'code': dept.code},
        'filters': _filters_out(date_from, date_to, subject),
        'groups': group_rows,
        'student_count': student_count,
        'totals': dept_totals,
        'average': round(sum(all_values) / len(all_values), 2) if all_values else None,
        'grades_count': len(all_values),
    }