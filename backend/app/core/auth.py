from __future__ import annotations

import uuid
from collections.abc import Iterator

import redis
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..db import get_db, get_redis_client
from ..models import (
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
from .errors import ApiError
from .sessions import get_session


def get_db_session() -> Iterator[Session]:
    yield from get_db()


def get_redis() -> redis.Redis:
    return get_redis_client()


def get_session_payload(
    request: Request,
    settings: Settings = Depends(get_settings),
    redis_client: redis.Redis = Depends(get_redis),
) -> dict:
    session_id = request.cookies.get(settings.session_cookie_name)
    payload = get_session(redis_client, session_id)
    if payload is None:
        raise ApiError(status_code=401, code="unauthenticated", message="Требуется вход.")
    return payload


def get_current_user(
    db: Session = Depends(get_db_session),
    payload: dict = Depends(get_session_payload),
) -> User:
    try:
        user_id = uuid.UUID(str(payload.get("user_id")))
    except (TypeError, ValueError):
        raise ApiError(
            status_code=401, code="unauthenticated", message="Требуется вход."
        ) from None
    user = db.get(User, user_id)
    if user is None:
        raise ApiError(status_code=401, code="unauthenticated", message="Требуется вход.")
    if user.is_blocked:
        raise ApiError(status_code=403, code="account_blocked", message="Аккаунт заблокирован.")
    return user


def require_csrf(
    request: Request,
    settings: Settings = Depends(get_settings),
    payload: dict = Depends(get_session_payload),
) -> None:
    token = request.headers.get(settings.csrf_header_name)
    if not token or token != payload.get("csrf_token"):
        raise ApiError(
            status_code=403, code="csrf_invalid", message="Недействительный CSRF-токен."
        )


def require_role(*roles: UserRole):
    def _check(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise ApiError(status_code=403, code="forbidden", message="Недостаточно прав.")
        return user

    return _check


def accessible_group_ids(db: Session, user: User) -> set[uuid.UUID]:
    if user.role == UserRole.OWNER:
        return {group.id for group in db.query(Group).all()}
    ids: set[uuid.UUID] = set()
    if user.role == UserRole.DEPARTMENT_HEAD:
        dept_ids = {
            a.department_id
            for a in db.query(DepartmentHeadAssignment)
            .filter_by(user_id=user.id, revoked_at=None)
            .all()
        }
        ids.update(
            g.id for g in db.query(Group).filter(Group.department_id.in_(dept_ids)).all()
        )
    if user.role == UserRole.CURATOR:
        ids.update(
            a.group_id
            for a in db.query(CuratorAssignment)
            .filter_by(user_id=user.id, revoked_at=None)
            .all()
        )
    if user.student_profile_id is not None:
        ids.update(
            m.group_id
            for m in db.query(GroupMembership)
            .filter_by(student_profile_id=user.student_profile_id, ended_at=None)
            .all()
        )
    return ids


def accessible_department_ids(db: Session, user: User) -> set[uuid.UUID]:
    if user.role == UserRole.OWNER:
        return {dept.id for dept in db.query(Department).all()}
    ids = {
        a.department_id
        for a in db.query(DepartmentHeadAssignment)
        .filter_by(user_id=user.id, revoked_at=None)
        .all()
    }
    group_ids = accessible_group_ids(db, user)
    if group_ids:
        ids.update(
            g.department_id
            for g in db.query(Group).filter(Group.id.in_(group_ids)).all()
        )
    return ids


def active_starosta_assignment(db: Session, user: User) -> StarostaAssignment | None:
    if user.student_profile_id is None:
        return None
    return (
        db.query(StarostaAssignment)
        .filter_by(student_profile_id=user.student_profile_id, revoked_at=None)
        .one_or_none()
    )


def profile_group_ids(db: Session, profile_id: uuid.UUID) -> set[uuid.UUID]:
    return {
        m.group_id
        for m in db.query(GroupMembership)
        .filter_by(student_profile_id=profile_id, ended_at=None)
        .all()
    }


def can_access_group(db: Session, user: User, group_id: uuid.UUID) -> bool:
    return group_id in accessible_group_ids(db, user)


def assert_group_access(db: Session, user: User, group_id: uuid.UUID) -> Group:
    group = db.get(Group, group_id)
    if group is None:
        raise ApiError(status_code=404, code="not_found", message="Группа не найдена.")
    if not can_access_group(db, user, group_id):
        raise ApiError(status_code=403, code="forbidden", message="Нет доступа к этой группе.")
    return group


def can_access_student_profile(db: Session, user: User, profile_id: uuid.UUID) -> bool:
    if user.role == UserRole.OWNER:
        return True
    if user.student_profile_id == profile_id:
        return True
    target_groups = profile_group_ids(db, profile_id)
    if not target_groups:
        return False
    if user.role == UserRole.CURATOR:
        curator_groups = {
            a.group_id
            for a in db.query(CuratorAssignment)
            .filter_by(user_id=user.id, revoked_at=None)
            .all()
        }
        return bool(target_groups & curator_groups)
    if user.role == UserRole.DEPARTMENT_HEAD:
        dept_ids = {
            a.department_id
            for a in db.query(DepartmentHeadAssignment)
            .filter_by(user_id=user.id, revoked_at=None)
            .all()
        }
        target_depts = {
            g.department_id
            for g in db.query(Group).filter(Group.id.in_(target_groups)).all()
        }
        return bool(target_depts & dept_ids)
    if user.role == UserRole.STUDENT:
        assignment = active_starosta_assignment(db, user)
        return assignment is not None and assignment.group_id in target_groups
    return False


def assert_student_access(
    db: Session, user: User, profile_id: uuid.UUID
) -> StudentProfile:
    profile = db.get(StudentProfile, profile_id)
    if profile is None:
        raise ApiError(
            status_code=404, code="not_found", message="Карточка студента не найдена."
        )
    if not can_access_student_profile(db, user, profile_id):
        raise ApiError(
            status_code=403, code="forbidden", message="Нет доступа к этой карточке."
        )
    return profile