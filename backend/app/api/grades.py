from __future__ import annotations

import uuid
from datetime import date as date_type

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.audit import write_audit
from ..core.auth import (
    active_starosta_assignment,
    assert_group_access,
    assert_student_access,
    get_current_user,
    get_db_session,
    profile_group_ids,
    require_csrf,
)
from ..core.errors import ApiError
from ..models import (
    CuratorAssignment,
    Grade,
    GradeChange,
    Group,
    GroupMembership,
    StudentProfile,
    User,
    UserRole,
)

router = APIRouter(tags=["grades"])


class GradeCreateRequest(BaseModel):
    student_profile_id: uuid.UUID
    subject: str = Field(min_length=1, max_length=500)
    date: date_type
    value: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


class GradeUpdateRequest(BaseModel):
    subject: str | None = Field(default=None, min_length=1, max_length=500)
    date: date_type | None = None
    value: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


def _is_group_curator(db: Session, user: User, group_id: uuid.UUID) -> bool:
    if user.role != UserRole.CURATOR:
        return False
    return (
        db.query(CuratorAssignment)
        .filter_by(group_id=group_id, user_id=user.id, revoked_at=None)
        .one_or_none()
        is not None
    )


def _can_manage_grades(db: Session, user: User, group_id: uuid.UUID) -> bool:
    """Владелец и куратор своей группы — полностью; староста — только при разрешении."""
    if user.role == UserRole.OWNER:
        return True
    if _is_group_curator(db, user, group_id):
        return True
    assignment = active_starosta_assignment(db, user)
    return (
        assignment is not None
        and assignment.group_id == group_id
        and assignment.can_manage_grades
    )


def _assert_can_manage_group(db: Session, user: User, group_id: uuid.UUID) -> Group:
    group = assert_group_access(db, user, group_id)
    if not _can_manage_grades(db, user, group_id):
        raise ApiError(
            status_code=403,
            code="forbidden",
            message="Нет разрешения работать с оценками этой группы.",
        )
    return group


def _members(db: Session, group_id: uuid.UUID) -> list[StudentProfile]:
    return (
        db.query(StudentProfile)
        .join(GroupMembership, GroupMembership.student_profile_id == StudentProfile.id)
        .filter(GroupMembership.group_id == group_id, GroupMembership.ended_at.is_(None))
        .order_by(StudentProfile.last_name, StudentProfile.first_name)
        .all()
    )


def _grade_values(grade: Grade) -> dict:
    return {
        "group_id": str(grade.group_id),
        "student_profile_id": str(grade.student_profile_id),
        "subject": grade.subject,
        "date": grade.date.isoformat(),
        "value": grade.value,
        "comment": grade.comment,
    }


def _grade_out(grade: Grade) -> dict:
    return {
        "id": grade.id,
        "group_id": grade.group_id,
        "student_profile_id": grade.student_profile_id,
        "student_name": grade.student_profile.full_name if grade.student_profile else None,
        "subject": grade.subject,
        "date": grade.date.isoformat(),
        "value": grade.value,
        "comment": grade.comment,
        "created_by_user_id": grade.created_by_user_id,
        "created_by_name": grade.created_by.full_name if grade.created_by else None,
        "updated_by_user_id": grade.updated_by_user_id,
        "updated_by_name": grade.updated_by.full_name if grade.updated_by else None,
        "created_at": grade.created_at.isoformat() if grade.created_at else None,
        "updated_at": grade.updated_at.isoformat() if grade.updated_at else None,
    }


def _average(grades: list[Grade]) -> float | None:
    if not grades:
        return None
    return round(sum(grade.value for grade in grades) / len(grades), 2)


def _clean_subject(raw: str) -> str:
    subject = raw.strip()
    if not subject:
        raise ApiError(status_code=400, code="bad_request", message="Укажите предмет.")
    return subject


def _clean_comment(raw: str | None) -> str | None:
    if raw is None:
        return None
    return raw.strip() or None


def _record_change(
    db: Session,
    *,
    actor: User,
    grade: Grade,
    action: str,
    old_values: dict | None,
) -> None:
    new_values = _grade_values(grade)
    db.add(
        GradeChange(
            grade_id=grade.id,
            student_profile_id=grade.student_profile_id,
            actor_user_id=actor.id,
            action=action,
            old_values=old_values,
            new_values=new_values,
        )
    )
    write_audit(
        db,
        actor=actor,
        action=action,
        entity_type="grade",
        entity_id=grade.id,
        old_values=old_values,
        new_values=new_values,
    )


def _student_grades_out(db: Session, profile: StudentProfile) -> dict:
    grades = (
        db.query(Grade)
        .filter_by(student_profile_id=profile.id)
        .order_by(Grade.date.desc(), Grade.created_at.desc())
        .all()
    )
    return {
        "student": {"id": profile.id, "full_name": profile.full_name},
        "grades": [_grade_out(grade) for grade in grades],
        "average": _average(grades),
    }


@router.get("/grades/groups/{group_id}")
def list_group_grades(
    group_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    group = _assert_can_manage_group(db, user, group_id)
    grades = (
        db.query(Grade)
        .filter_by(group_id=group.id)
        .order_by(Grade.date.desc(), Grade.created_at.desc())
        .all()
    )
    return {
        "group": {"id": group.id, "name": group.name, "schedule_name": group.schedule_name},
        "members": [
            {"student_profile_id": member.id, "full_name": member.full_name}
            for member in _members(db, group.id)
        ],
        "subjects": sorted({grade.subject for grade in grades}),
        "grades": [_grade_out(grade) for grade in grades],
        "average": _average(grades),
        "permissions": {"can_manage_grades": True},
    }


@router.post("/grades/groups/{group_id}", status_code=201)
def create_grade(
    group_id: uuid.UUID,
    payload: GradeCreateRequest,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    group = _assert_can_manage_group(db, user, group_id)
    member_ids = {member.id for member in _members(db, group.id)}
    if payload.student_profile_id not in member_ids:
        raise ApiError(
            status_code=400,
            code="bad_request",
            message="Студент не состоит в этой группе.",
        )
    grade = Grade(
        group_id=group.id,
        student_profile_id=payload.student_profile_id,
        subject=_clean_subject(payload.subject),
        date=payload.date,
        value=payload.value,
        comment=_clean_comment(payload.comment),
        created_by_user_id=user.id,
        updated_by_user_id=user.id,
    )
    db.add(grade)
    db.flush()
    _record_change(db, actor=user, grade=grade, action="grade.created", old_values=None)
    db.commit()
    db.refresh(grade)
    return _grade_out(grade)


@router.patch("/grades/{grade_id}")
def update_grade(
    grade_id: uuid.UUID,
    payload: GradeUpdateRequest,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    grade = db.get(Grade, grade_id)
    if grade is None:
        raise ApiError(status_code=404, code="not_found", message="Оценка не найдена.")
    _assert_can_manage_group(db, user, grade.group_id)
    if not payload.model_fields_set:
        raise ApiError(
            status_code=400, code="bad_request", message="Укажите, что исправить в оценке."
        )
    old_values = _grade_values(grade)
    if "subject" in payload.model_fields_set:
        if payload.subject is None:
            raise ApiError(status_code=400, code="bad_request", message="Укажите предмет.")
        grade.subject = _clean_subject(payload.subject)
    if "date" in payload.model_fields_set:
        if payload.date is None:
            raise ApiError(status_code=400, code="bad_request", message="Укажите дату.")
        grade.date = payload.date
    if "value" in payload.model_fields_set:
        if payload.value is None:
            raise ApiError(
                status_code=400,
                code="bad_request",
                message="Укажите значение оценки от 1 до 5.",
            )
        grade.value = payload.value
    if "comment" in payload.model_fields_set:
        grade.comment = _clean_comment(payload.comment)
    if _grade_values(grade) == old_values:
        return _grade_out(grade)
    grade.updated_by_user_id = user.id
    db.flush()
    _record_change(db, actor=user, grade=grade, action="grade.updated", old_values=old_values)
    db.commit()
    db.refresh(grade)
    return _grade_out(grade)


@router.delete("/grades/{grade_id}", status_code=204)
def delete_grade(
    grade_id: uuid.UUID,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> None:
    grade = db.get(Grade, grade_id)
    if grade is None:
        raise ApiError(status_code=404, code="not_found", message="Оценка не найдена.")
    _assert_can_manage_group(db, user, grade.group_id)
    old_values = _grade_values(grade)
    write_audit(
        db,
        actor=user,
        action="grade.deleted",
        entity_type="grade",
        entity_id=grade.id,
        old_values=old_values,
        new_values=None,
    )
    db.delete(grade)
    db.commit()


@router.get("/grades/me")
def list_my_grades(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    if user.student_profile_id is None:
        return {"student": None, "grades": [], "average": None}
    profile = db.get(StudentProfile, user.student_profile_id)
    if profile is None:
        return {"student": None, "grades": [], "average": None}
    return _student_grades_out(db, profile)


@router.get("/grades/students/{profile_id}")
def list_student_grades(
    profile_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    profile = assert_student_access(db, user, profile_id)
    if user.student_profile_id == profile_id or user.role == UserRole.OWNER:
        return _student_grades_out(db, profile)
    # Заведующий видит только сводки отделения, а староста — оценки группы
    # только при отдельном разрешении; куратор — только своих групп.
    group_ids = profile_group_ids(db, profile_id)
    if any(_can_manage_grades(db, user, group_id) for group_id in group_ids):
        return _student_grades_out(db, profile)
    raise ApiError(
        status_code=403, code="forbidden", message="Нет доступа к оценкам этого студента."
    )


@router.get("/grades/{grade_id}/history")
def get_grade_history(
    grade_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> list[dict]:
    grade = db.get(Grade, grade_id)
    if grade is None:
        raise ApiError(status_code=404, code="not_found", message="Оценка не найдена.")
    if user.student_profile_id != grade.student_profile_id:
        _assert_can_manage_group(db, user, grade.group_id)
    changes = (
        db.query(GradeChange)
        .filter_by(grade_id=grade.id)
        .order_by(GradeChange.created_at, GradeChange.id)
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