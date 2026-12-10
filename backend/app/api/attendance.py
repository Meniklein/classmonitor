from __future__ import annotations

import io
import uuid
from datetime import date as date_type
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.audit import write_audit
from ..core.auth import (
    active_starosta_assignment,
    assert_group_access,
    get_current_user,
    get_db_session,
    require_csrf,
)
from ..core.errors import ApiError
from ..core.schedule import ScheduleService, ScheduleUpstreamError, parse_schedule_query
from ..models import (
    AttendanceChange,
    AttendanceEntry,
    AttendanceLesson,
    AttendanceStatus,
    Group,
    GroupMembership,
    StudentProfile,
    User,
    UserRole,
)
from .schedule import get_schedule_service

router = APIRouter(tags=["attendance"])

WeekParity = Literal["even", "odd"]


class AbsentEntryRequest(BaseModel):
    student_profile_id: uuid.UUID
    status: Literal["excused", "unexcused", "late"]
    comment: str | None = Field(default=None, max_length=1000)


class LessonSaveRequest(BaseModel):
    date: date_type
    week: WeekParity
    expected_version: int = Field(ge=0)
    absent: list[AbsentEntryRequest] = Field(default_factory=list)
    present: list[uuid.UUID] = Field(default_factory=list)
    unmarked: list[uuid.UUID] = Field(default_factory=list)
    cancelled: bool = False
    cancel_reason: str | None = Field(default=None, max_length=1000)


class ExcusedDayRequest(BaseModel):
    date: date_type
    week: WeekParity
    student_profile_id: uuid.UUID
    comment: str = Field(min_length=1, max_length=1000)
    expected_versions: dict[str, int] = Field(default_factory=dict)


def _permissions(db: Session, user: User, group_id: uuid.UUID) -> tuple[bool, bool, bool]:
    """(чтение журнала, отметки посещаемости, уважительные причины)."""
    if user.role == UserRole.OWNER:
        return True, True, True
    if user.role == UserRole.CURATOR:
        return True, True, True
    if user.role == UserRole.DEPARTMENT_HEAD:
        return True, False, False
    assignment = active_starosta_assignment(db, user)
    if assignment is not None and assignment.group_id == group_id:
        return True, assignment.can_mark_attendance, assignment.can_mark_excused
    return False, False, False


def _assert_can_read(db: Session, user: User, group_id: uuid.UUID) -> Group:
    group = assert_group_access(db, user, group_id)
    can_read, _attendance, _excused = _permissions(db, user, group_id)
    if not can_read:
        raise ApiError(status_code=403, code="forbidden", message="Нет доступа к журналу группы.")
    return group


def _members(db: Session, group_id: uuid.UUID) -> list[StudentProfile]:
    return (
        db.query(StudentProfile)
        .join(GroupMembership, GroupMembership.student_profile_id == StudentProfile.id)
        .filter(GroupMembership.group_id == group_id, GroupMembership.ended_at.is_(None))
        .order_by(StudentProfile.last_name, StudentProfile.first_name)
        .all()
    )


async def _schedule_day(service: ScheduleService, group: Group, day: str, week: str) -> dict:
    if not group.schedule_name:
        raise ApiError(
            status_code=400,
            code="schedule_not_bound",
            message="Группа не привязана к расписанию: укажите имя группы в расписании.",
        )
    query = parse_schedule_query(group.schedule_name, day, week)
    if query is None:
        raise ApiError(
            status_code=400,
            code="invalid_attendance_query",
            message="Укажите полную календарную дату и чётность недели.",
        )
    try:
        return await service.get_day(query)
    except ScheduleUpstreamError as exc:
        raise ApiError(status_code=503, code="schedule_unavailable", message=str(exc)) from exc


def _marked_lessons(
    db: Session, group_id: uuid.UUID, day: date_type
) -> dict[int, AttendanceLesson]:
    rows = (
        db.query(AttendanceLesson)
        .filter_by(group_id=group_id, date=day)
        .order_by(AttendanceLesson.lesson_number)
        .all()
    )
    return {row.lesson_number: row for row in rows}


def _entry_out(profile: StudentProfile, entry: AttendanceEntry | None) -> dict:
    return {
        "student_profile_id": profile.id,
        "full_name": profile.full_name,
        "status": entry.status.value if entry is not None else None,
        "comment": entry.comment if entry is not None else None,
        "missed_hours": entry.missed_hours if entry is not None else 0,
    }


def _day_out(
    db: Session,
    user: User,
    group: Group,
    day: date_type,
    week: str,
    schedule: dict,
) -> dict:
    members = _members(db, group.id)
    member_ids = {member.id for member in members}
    marked = _marked_lessons(db, group.id, day)
    entries_by_lesson: dict[uuid.UUID, dict[uuid.UUID, AttendanceEntry]] = {}
    if marked:
        rows = (
            db.query(AttendanceEntry)
            .filter(AttendanceEntry.lesson_id.in_([row.id for row in marked.values()]))
            .all()
        )
        for row in rows:
            entries_by_lesson.setdefault(row.lesson_id, {})[row.student_profile_id] = row
    profiles = {member.id: member for member in members}
    extra_ids = {
        profile_id
        for entries in entries_by_lesson.values()
        for profile_id in entries
        if profile_id not in profiles
    }
    if extra_ids:
        for profile in db.query(StudentProfile).filter(StudentProfile.id.in_(extra_ids)).all():
            profiles[profile.id] = profile

    def lesson_out(schedule_lesson: dict | None, record: AttendanceLesson | None) -> dict:
        entries = entries_by_lesson.get(record.id, {}) if record is not None else {}
        if record is not None and record.is_cancelled:
            state = "cancelled"
        elif record is None or not entries:
            state = "unmarked"
        elif member_ids <= set(entries):
            state = "marked"
        else:
            state = "partial"
        ordered = [profiles[pid] for pid in profiles if pid in member_ids or pid in entries]
        ordered.sort(key=lambda p: (p.id not in member_ids, p.last_name, p.first_name))
        if record is not None:
            lesson_number = record.lesson_number
            display_number = record.display_number
            subject = record.subject
            lesson_time = record.lesson_time
            hours = record.hours
            version = record.version
            attendance_lesson_id = record.id
            is_cancelled = record.is_cancelled
            cancel_reason = record.cancel_reason
        else:
            assert schedule_lesson is not None
            lesson_number = schedule_lesson["lessonNumber"]
            display_number = schedule_lesson.get("displayNumber")
            subject = schedule_lesson["subject"]
            lesson_time = schedule_lesson.get("time")
            hours = 2
            version = 0
            attendance_lesson_id = None
            is_cancelled = False
            cancel_reason = None
        return {
            "lesson_number": lesson_number,
            "display_number": display_number,
            "subject": subject,
            "time": lesson_time,
            "teacher": schedule_lesson.get("teacher") if schedule_lesson else None,
            "room": schedule_lesson.get("room") if schedule_lesson else None,
            "hours": hours,
            "state": state,
            "is_cancelled": is_cancelled,
            "cancel_reason": cancel_reason,
            "version": version,
            "attendance_lesson_id": attendance_lesson_id,
            "in_schedule": schedule_lesson is not None,
            "entries": [_entry_out(profile, entries.get(profile.id)) for profile in ordered],
        }

    lessons: list[dict] = []
    seen_numbers: set[int] = set()
    for schedule_lesson in schedule.get("lessons", []):
        number = schedule_lesson.get("lessonNumber")
        if number is None:
            lessons.append(
                {
                    "lesson_number": None,
                    "display_number": schedule_lesson.get("displayNumber"),
                    "subject": schedule_lesson["subject"],
                    "time": schedule_lesson.get("time"),
                    "teacher": schedule_lesson.get("teacher"),
                    "room": schedule_lesson.get("room"),
                    "hours": 2,
                    "state": "unmarked",
                    "version": 0,
                    "attendance_lesson_id": None,
                    "in_schedule": True,
                    "entries": [_entry_out(member, None) for member in members],
                }
            )
            continue
        seen_numbers.add(number)
        lessons.append(lesson_out(schedule_lesson, marked.get(number)))
    for number, record in marked.items():
        if number not in seen_numbers:
            lessons.append(lesson_out(None, record))
    lessons.sort(key=lambda item: item["lesson_number"] or 0)
    _read, can_attendance, can_excused = _permissions(db, user, group.id)
    return {
        "group": {"id": group.id, "name": group.name, "schedule_name": group.schedule_name},
        "date": day.isoformat(),
        "week": week,
        "schedule": {
            "type": schedule.get("type"),
            "source": schedule.get("source"),
            "synced_at": schedule.get("syncedAt"),
        },
        "members": [
            {"student_profile_id": member.id, "full_name": member.full_name} for member in members
        ],
        "lessons": lessons,
        "unmarked_lesson_numbers": [
            item["lesson_number"] for item in lessons if item["state"] == "unmarked"
        ],
        "permissions": {
            "can_mark_attendance": can_attendance,
            "can_mark_excused": can_excused,
        },
    }


def _entry_values(entry: AttendanceEntry | None) -> dict | None:
    if entry is None:
        return None
    return {
        "status": entry.status.value,
        "comment": entry.comment,
        "missed_hours": entry.missed_hours,
    }


def _upsert_entry(
    db: Session,
    *,
    actor: User,
    lesson: AttendanceLesson,
    profile_id: uuid.UUID,
    status: AttendanceStatus,
    comment: str | None,
    action: str,
) -> bool:
    entry = (
        db.query(AttendanceEntry)
        .filter_by(lesson_id=lesson.id, student_profile_id=profile_id)
        .one_or_none()
    )
    missed_hours = (
        0 if status in (AttendanceStatus.PRESENT, AttendanceStatus.LATE) else lesson.hours
    )
    old_values = _entry_values(entry)
    new_values = {"status": status.value, "comment": comment, "missed_hours": missed_hours}
    if old_values == new_values:
        return False
    if entry is None:
        entry = AttendanceEntry(lesson_id=lesson.id, student_profile_id=profile_id)
        db.add(entry)
    entry.status = status
    entry.comment = comment
    entry.missed_hours = missed_hours
    db.flush()
    db.add(
        AttendanceChange(
            lesson_id=lesson.id,
            entry_id=entry.id,
            student_profile_id=profile_id,
            actor_user_id=actor.id,
            action=action,
            old_values=old_values,
            new_values=new_values,
        )
    )
    return True


def _clear_entry(
    db: Session,
    *,
    actor: User,
    lesson: AttendanceLesson,
    profile_id: uuid.UUID,
    action: str,
) -> bool:
    entry = (
        db.query(AttendanceEntry)
        .filter_by(lesson_id=lesson.id, student_profile_id=profile_id)
        .one_or_none()
    )
    if entry is None:
        return False
    old_values = _entry_values(entry)
    db.delete(entry)
    db.flush()
    db.add(
        AttendanceChange(
            lesson_id=lesson.id,
            entry_id=None,
            student_profile_id=profile_id,
            actor_user_id=actor.id,
            action=action,
            old_values=old_values,
            new_values=None,
        )
    )
    return True


def _new_lesson(
    group: Group,
    day: date_type,
    week: str,
    schedule_lesson: dict,
    schedule: dict,
    actor: User,
) -> AttendanceLesson:
    return AttendanceLesson(
        group_id=group.id,
        date=day,
        week_parity=week,
        lesson_number=schedule_lesson["lessonNumber"],
        display_number=schedule_lesson.get("displayNumber") or None,
        subject=schedule_lesson["subject"],
        lesson_time=schedule_lesson.get("time") or None,
        hours=2,
        schedule_type=schedule.get("type"),
        schedule_source=schedule.get("source"),
        version=1,
        marked_by_user_id=actor.id,
    )


def _commit_or_version_conflict(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(
            status_code=409,
            code="attendance_version_conflict",
            message="Журнал уже изменили. Обновите данные и повторите сохранение.",
        ) from None


def _version_conflict(current_version: int) -> ApiError:
    return ApiError(
        status_code=409,
        code="attendance_version_conflict",
        message="Журнал уже изменили. Обновите данные и повторите сохранение.",
        details={"current_version": current_version},
    )


@router.get("/attendance/groups/{group_id}/day")
async def get_attendance_day(
    group_id: uuid.UUID,
    date: str = Query(),
    week: WeekParity = Query(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
    service: ScheduleService = Depends(get_schedule_service),
) -> dict:
    group = _assert_can_read(db, user, group_id)
    schedule = await _schedule_day(service, group, date, week)
    return _day_out(db, user, group, date_type.fromisoformat(date), week, schedule)


@router.put("/attendance/groups/{group_id}/lessons/{lesson_number}")
async def save_attendance_lesson(
    group_id: uuid.UUID,
    lesson_number: int,
    payload: LessonSaveRequest,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
    service: ScheduleService = Depends(get_schedule_service),
) -> dict:
    group = _assert_can_read(db, user, group_id)
    _read, can_attendance, can_excused = _permissions(db, user, group_id)
    if not can_attendance:
        raise ApiError(
            status_code=403,
            code="forbidden",
            message="Нет разрешения отмечать посещаемость этой группы.",
        )
    if any(item.status == "excused" for item in payload.absent) and not can_excused:
        raise ApiError(
            status_code=403,
            code="forbidden",
            message="Нет разрешения ставить уважительные причины этой группе.",
        )
    absent_ids = [item.student_profile_id for item in payload.absent]
    listed_ids = absent_ids + payload.present + payload.unmarked
    if len(set(listed_ids)) != len(listed_ids):
        raise ApiError(status_code=400, code="bad_request", message="Студент указан дважды.")
    members = _members(db, group.id)
    member_ids = {member.id for member in members}
    if not set(listed_ids) <= member_ids:
        raise ApiError(
            status_code=400,
            code="bad_request",
            message="Студент не состоит в этой группе.",
        )
    absent: dict[uuid.UUID, tuple[AttendanceStatus, str | None]] = {}
    for item in payload.absent:
        comment = item.comment.strip() if item.comment else None
        if item.status == "excused" and not comment:
            raise ApiError(
                status_code=400,
                code="comment_required",
                message="Для уважительной причины обязателен комментарий.",
            )
        absent[item.student_profile_id] = (AttendanceStatus(item.status), comment)
    schedule = await _schedule_day(service, group, payload.date.isoformat(), payload.week)
    schedule_lesson = next(
        (item for item in schedule.get("lessons", []) if item.get("lessonNumber") == lesson_number),
        None,
    )
    record = (
        db.query(AttendanceLesson)
        .filter_by(group_id=group.id, date=payload.date, lesson_number=lesson_number)
        .one_or_none()
    )
    if schedule_lesson is None and record is None:
        raise ApiError(
            status_code=400,
            code="lesson_not_in_schedule",
            message="Такой пары нет в расписании группы на эту дату.",
        )
    current_version = record.version if record is not None else 0
    if payload.expected_version != current_version:
        raise _version_conflict(current_version)
    created = record is None
    if record is None:
        assert schedule_lesson is not None
        record = _new_lesson(group, payload.date, payload.week, schedule_lesson, schedule, user)
        db.add(record)
        db.flush()
    else:
        record.version += 1
        record.marked_by_user_id = user.id
    if payload.cancelled:
        record.is_cancelled = True
        record.cancel_reason = (
            payload.cancel_reason.strip() if payload.cancel_reason else None
        ) or None
        for member in members:
            _clear_entry(
                db,
                actor=user,
                lesson=record,
                profile_id=member.id,
                action="attendance.entry_cleared",
            )
    else:
        record.is_cancelled = False
        record.cancel_reason = None
        unmarked_ids = set(payload.unmarked)
        for member in members:
            if member.id in unmarked_ids:
                _clear_entry(
                    db,
                    actor=user,
                    lesson=record,
                    profile_id=member.id,
                    action="attendance.entry_cleared",
                )
                continue
            status, comment = absent.get(member.id, (AttendanceStatus.PRESENT, None))
            _upsert_entry(
                db,
                actor=user,
                lesson=record,
                profile_id=member.id,
                status=status,
                comment=comment,
                action="attendance.entry_saved",
            )
    write_audit(
        db,
        actor=user,
        action="attendance.lesson_saved",
        entity_type="attendance_lesson",
        entity_id=record.id,
        old_values={"version": current_version, "state": "unmarked" if created else "marked"},
        new_values={
            "version": record.version,
            "group_id": str(group.id),
            "date": payload.date.isoformat(),
            "lesson_number": lesson_number,
            "absent": [
                {"student_profile_id": str(pid), "status": status.value}
                for pid, (status, _comment) in absent.items()
            ],
            "present": [str(pid) for pid in payload.present],
            "unmarked": [str(pid) for pid in payload.unmarked],
            "cancelled": payload.cancelled,
            "cancel_reason": record.cancel_reason,
        },
    )
    _commit_or_version_conflict(db)
    return _day_out(db, user, group, payload.date, payload.week, schedule)


@router.post("/attendance/groups/{group_id}/excused-day")
async def apply_excused_day(
    group_id: uuid.UUID,
    payload: ExcusedDayRequest,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
    service: ScheduleService = Depends(get_schedule_service),
) -> dict:
    group = _assert_can_read(db, user, group_id)
    _read, _can_attendance, can_excused = _permissions(db, user, group_id)
    if not can_excused:
        raise ApiError(
            status_code=403,
            code="forbidden",
            message="Нет разрешения ставить уважительные причины этой группе.",
        )
    comment = payload.comment.strip()
    if not comment:
        raise ApiError(
            status_code=400,
            code="comment_required",
            message="Для уважительной причины обязателен комментарий.",
        )
    member_ids = {member.id for member in _members(db, group.id)}
    if payload.student_profile_id not in member_ids:
        raise ApiError(
            status_code=400,
            code="bad_request",
            message="Студент не состоит в этой группе.",
        )
    schedule = await _schedule_day(service, group, payload.date.isoformat(), payload.week)
    marked = _marked_lessons(db, group.id, payload.date)
    schedule_lessons = [
        item
        for item in schedule.get("lessons", [])
        if item.get("lessonNumber") is not None
        and not (
            marked.get(item["lessonNumber"]) is not None
            and marked[item["lessonNumber"]].is_cancelled
        )
    ]
    if not schedule_lessons:
        raise ApiError(
            status_code=400,
            code="no_lessons",
            message="В этот день у группы нет пар в расписании.",
        )
    for schedule_lesson in schedule_lessons:
        number = schedule_lesson["lessonNumber"]
        record = marked.get(number)
        current_version = record.version if record is not None else 0
        expected = payload.expected_versions.get(str(number))
        if expected is not None and expected != current_version:
            raise _version_conflict(current_version)
    for schedule_lesson in schedule_lessons:
        number = schedule_lesson["lessonNumber"]
        record = marked.get(number)
        created = record is None
        if record is None:
            record = _new_lesson(group, payload.date, payload.week, schedule_lesson, schedule, user)
            db.add(record)
            db.flush()
        changed = _upsert_entry(
            db,
            actor=user,
            lesson=record,
            profile_id=payload.student_profile_id,
            status=AttendanceStatus.EXCUSED,
            comment=comment,
            action="attendance.excused_day_applied",
        )
        if not created and changed:
            record.version += 1
            record.marked_by_user_id = user.id
        if created or changed:
            write_audit(
                db,
                actor=user,
                action="attendance.excused_day_applied",
                entity_type="attendance_lesson",
                entity_id=record.id,
                new_values={
                    "version": record.version,
                    "group_id": str(group.id),
                    "date": payload.date.isoformat(),
                    "lesson_number": number,
                    "student_profile_id": str(payload.student_profile_id),
                    "status": "excused",
                },
            )
    _commit_or_version_conflict(db)
    return _day_out(db, user, group, payload.date, payload.week, schedule)


@router.get("/attendance/groups/{group_id}/export")
def export_attendance(
    group_id: uuid.UUID,
    date_from: date_type | None = Query(default=None),
    date_to: date_type | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> StreamingResponse:
    group = _assert_can_read(db, user, group_id)
    if date_from is not None and date_to is not None and date_from > date_to:
        raise ApiError(
            status_code=400, code="bad_request", message="Начало периода позже его конца."
        )
    members = _members(db, group.id)
    query = db.query(AttendanceLesson).filter_by(group_id=group.id, is_cancelled=False)
    if date_from is not None:
        query = query.filter(AttendanceLesson.date >= date_from)
    if date_to is not None:
        query = query.filter(AttendanceLesson.date <= date_to)
    lessons = query.order_by(AttendanceLesson.date, AttendanceLesson.lesson_number).all()
    entries = {}
    if lessons:
        rows = (
            db.query(AttendanceEntry)
            .filter(AttendanceEntry.lesson_id.in_([row.id for row in lessons]))
            .all()
        )
        entries = {(row.lesson_id, row.student_profile_id): row for row in rows}
    marks = {
        AttendanceStatus.PRESENT: "+",
        AttendanceStatus.LATE: "оп",
        AttendanceStatus.EXCUSED: "ув",
        AttendanceStatus.UNEXCUSED: "н",
    }
    wb = Workbook()
    ws = wb.active
    assert ws is not None  # новая книга всегда содержит активный лист
    ws.title = "Посещаемость"
    period_from = date_from.isoformat() if date_from else "..."
    period_to = date_to.isoformat() if date_to else "..."
    period = f"{period_from} — {period_to}"
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=5 + len(lessons))
    ws.cell(row=1, column=1, value=f"Посещаемость · {group.name} · {period}").font = Font(
        bold=True, size=14
    )
    headers = (
        ["№", "Студент"]
        + [f"{row.date.strftime('%d.%m')}\n{row.lesson_number} · {row.subject}" for row in lessons]
        + ["Пропусков всего", "из них по уважит.", "Опозданий"]
    )
    for col, value in enumerate(headers, start=1):
        cell = ws.cell(row=2, column=col, value=value)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="102A5C")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for index, member in enumerate(members, start=1):
        row_no = 2 + index
        missed = excused = late = 0
        ws.cell(row=row_no, column=1, value=index)
        ws.cell(row=row_no, column=2, value=member.full_name)
        for col, lesson in enumerate(lessons, start=3):
            entry = entries.get((lesson.id, member.id))
            mark = marks.get(entry.status, "?") if entry is not None else "?"
            if entry is not None and entry.status == AttendanceStatus.EXCUSED:
                missed += 1
                excused += 1
            elif entry is not None and entry.status == AttendanceStatus.UNEXCUSED:
                missed += 1
            elif entry is not None and entry.status == AttendanceStatus.LATE:
                late += 1
            ws.cell(row=row_no, column=col, value=mark).alignment = Alignment(horizontal="center")
        ws.cell(row=row_no, column=3 + len(lessons), value=missed).alignment = Alignment(
            horizontal="center"
        )
        ws.cell(row=row_no, column=4 + len(lessons), value=excused).alignment = Alignment(
            horizontal="center"
        )
        ws.cell(row=row_no, column=5 + len(lessons), value=late).alignment = Alignment(
            horizontal="center"
        )
    legend_row = 4 + len(members)
    ws.merge_cells(
        start_row=legend_row, start_column=1, end_row=legend_row, end_column=5 + len(lessons)
    )
    ws.cell(
        row=legend_row,
        column=1,
        value=(
            "Обозначения: + на паре · оп опоздал · н не был · ? не ответил · "
            "ув уважительная причина (не пропуск)"
        ),
    ).font = Font(italic=True)
    ws.column_dimensions["B"].width = 32
    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    filename = f"journal-{date_from or 'all'}-{date_to or 'all'}.xlsx"
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/attendance/groups/{group_id}/lessons/{lesson_number}/history")
def get_attendance_history(
    group_id: uuid.UUID,
    lesson_number: int,
    date: date_type = Query(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> list[dict]:
    group = _assert_can_read(db, user, group_id)
    record = (
        db.query(AttendanceLesson)
        .filter_by(group_id=group.id, date=date, lesson_number=lesson_number)
        .one_or_none()
    )
    if record is None:
        return []
    changes = (
        db.query(AttendanceChange)
        .filter_by(lesson_id=record.id)
        .order_by(AttendanceChange.created_at, AttendanceChange.id)
        .all()
    )
    return [
        {
            "id": change.id,
            "action": change.action,
            "actor_user_id": change.actor_user_id,
            "actor_name": change.actor.full_name if change.actor is not None else None,
            "student_profile_id": change.student_profile_id,
            "student_name": (
                change.student_profile.full_name if change.student_profile is not None else None
            ),
            "old_values": change.old_values,
            "new_values": change.new_values,
            "created_at": change.created_at.isoformat() if change.created_at else None,
        }
        for change in changes
    ]
