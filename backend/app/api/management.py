from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.audit import write_audit
from ..core.auth import (
    accessible_department_ids,
    accessible_group_ids,
    assert_group_access,
    get_current_user,
    get_db_session,
    require_csrf,
    require_role,
)
from ..core.errors import ApiError
from ..core.security import hash_password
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

router = APIRouter(tags=["management"])


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=1, max_length=50)


class GroupCreate(BaseModel):
    department_id: uuid.UUID
    name: str = Field(min_length=1, max_length=100)
    schedule_name: str | None = Field(default=None, max_length=100)


class GroupUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    schedule_name: str | None = Field(default=None, max_length=100)
    is_active: bool | None = None


class UserCreate(BaseModel):
    username: str | None = Field(default=None, min_length=3, max_length=64)
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=255)
    role: UserRole
    student_profile_id: uuid.UUID | None = None


class LinkProfileRequest(BaseModel):
    student_profile_id: uuid.UUID


class MemberCreate(BaseModel):
    student_profile_id: uuid.UUID | None = None
    last_name: str | None = Field(default=None, max_length=100)
    first_name: str | None = Field(default=None, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)


class AssignUserRequest(BaseModel):
    user_id: uuid.UUID


class StarostaAssignRequest(BaseModel):
    student_profile_id: uuid.UUID
    can_mark_attendance: bool = False
    can_mark_excused: bool = False
    can_manage_grades: bool = False


class StarostaPermissionsRequest(BaseModel):
    can_mark_attendance: bool
    can_mark_excused: bool
    can_manage_grades: bool


def _commit_or_conflict(db: Session, message: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(status_code=409, code="conflict", message=message) from None


def _dept_out(dept: Department) -> dict:
    return {"id": dept.id, "name": dept.name, "code": dept.code}


def _group_out(db: Session, group: Group) -> dict:
    curator = (
        db.query(CuratorAssignment).filter_by(group_id=group.id, revoked_at=None).one_or_none()
    )
    starosta = (
        db.query(StarostaAssignment).filter_by(group_id=group.id, revoked_at=None).one_or_none()
    )
    return {
        "id": group.id,
        "name": group.name,
        "schedule_name": group.schedule_name,
        "department_id": group.department_id,
        "is_active": group.is_active,
        "curator_user_id": curator.user_id if curator else None,
        "starosta_profile_id": starosta.student_profile_id if starosta else None,
    }


def _user_out(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_blocked": user.is_blocked,
        "student_profile_id": user.student_profile_id,
    }


def _member_out(db: Session, membership: GroupMembership) -> dict:
    profile = membership.student_profile
    starosta = (
        db.query(StarostaAssignment)
        .filter_by(group_id=membership.group_id, student_profile_id=profile.id, revoked_at=None)
        .one_or_none()
    )
    account = db.query(User).filter_by(student_profile_id=profile.id).one_or_none()
    return {
        "id": membership.id,
        "group_id": membership.group_id,
        "student_profile_id": profile.id,
        "last_name": profile.last_name,
        "first_name": profile.first_name,
        "middle_name": profile.middle_name,
        "full_name": profile.full_name,
        "is_starosta": starosta is not None,
        "has_account": account is not None,
    }


def _assert_can_manage_group(db: Session, user: User, group_id: uuid.UUID) -> Group:
    group = assert_group_access(db, user, group_id)
    if user.role not in (UserRole.OWNER, UserRole.CURATOR):
        raise ApiError(status_code=403, code="forbidden", message="Недостаточно прав.")
    return group


def _revoke_active(
    db: Session, model, *, actor: User, action: str, entity_type: str, **filters
) -> None:
    for row in db.query(model).filter_by(revoked_at=None, **filters).all():
        row.revoked_at = datetime.now(UTC)
        write_audit(
            db,
            actor=actor,
            action=action,
            entity_type=entity_type,
            entity_id=row.id,
            old_values={"revoked_at": None},
            new_values={"revoked_at": row.revoked_at.isoformat()},
        )
    db.flush()


@router.get("/departments")
def list_departments(
    user: User = Depends(get_current_user), db: Session = Depends(get_db_session)
) -> list[dict]:
    ids = accessible_department_ids(db, user)
    if not ids:
        return []
    departments = (
        db.query(Department).filter(Department.id.in_(ids)).order_by(Department.name).all()
    )
    return [_dept_out(dept) for dept in departments]


@router.post("/departments")
def create_department(
    payload: DepartmentCreate,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> dict:
    dept = Department(name=payload.name.strip(), code=payload.code.strip())
    db.add(dept)
    db.flush()
    write_audit(
        db,
        actor=user,
        action="department.created",
        entity_type="department",
        entity_id=dept.id,
        new_values={"name": dept.name, "code": dept.code},
    )
    _commit_or_conflict(db, "Отделение с таким названием или кодом уже существует.")
    return _dept_out(dept)


@router.get("/departments/{department_id}/summary")
def department_summary(
    department_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    dept = db.get(Department, department_id)
    if dept is None:
        raise ApiError(status_code=404, code="not_found", message="Отделение не найдено.")
    if dept.id not in accessible_department_ids(db, user):
        raise ApiError(status_code=403, code="forbidden", message="Нет доступа к этому отделению.")
    groups = db.query(Group).filter_by(department_id=dept.id).order_by(Group.name).all()
    group_ids = [group.id for group in groups]
    student_count = 0
    if group_ids:
        student_count = (
            db.query(GroupMembership.student_profile_id)
            .filter(GroupMembership.group_id.in_(group_ids), GroupMembership.ended_at.is_(None))
            .distinct()
            .count()
        )
    return {
        "department": _dept_out(dept),
        "groups": [_group_out(db, group) for group in groups],
        "student_count": student_count,
    }


@router.post("/departments/{department_id}/head")
def assign_department_head(
    department_id: uuid.UUID,
    payload: AssignUserRequest,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> dict:
    dept = db.get(Department, department_id)
    if dept is None:
        raise ApiError(status_code=404, code="not_found", message="Отделение не найдено.")
    target = db.get(User, payload.user_id)
    if target is None or target.role != UserRole.DEPARTMENT_HEAD:
        raise ApiError(
            status_code=400, code="bad_request", message="Нужен аккаунт заведующего отделением."
        )
    _revoke_active(
        db,
        DepartmentHeadAssignment,
        actor=user,
        action="department_head.revoked",
        entity_type="department_head_assignment",
        department_id=dept.id,
    )
    _revoke_active(
        db,
        DepartmentHeadAssignment,
        actor=user,
        action="department_head.revoked",
        entity_type="department_head_assignment",
        user_id=target.id,
    )
    assignment = DepartmentHeadAssignment(
        department_id=dept.id, user_id=target.id, assigned_by_user_id=user.id
    )
    db.add(assignment)
    db.flush()
    write_audit(
        db,
        actor=user,
        action="department_head.assigned",
        entity_type="department_head_assignment",
        entity_id=assignment.id,
        new_values={"department_id": str(dept.id), "user_id": str(target.id)},
    )
    _commit_or_conflict(db, "Заведующий уже назначен.")
    return {"id": assignment.id, "department_id": dept.id, "user_id": target.id}


@router.get("/groups")
def list_groups(
    user: User = Depends(get_current_user), db: Session = Depends(get_db_session)
) -> list[dict]:
    ids = accessible_group_ids(db, user)
    if not ids:
        return []
    groups = db.query(Group).filter(Group.id.in_(ids)).order_by(Group.name).all()
    return [_group_out(db, group) for group in groups]


@router.post("/groups")
def create_group(
    payload: GroupCreate,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> dict:
    dept = db.get(Department, payload.department_id)
    if dept is None:
        raise ApiError(status_code=404, code="not_found", message="Отделение не найдено.")
    group = Group(
        name=payload.name.strip(),
        department_id=dept.id,
        schedule_name=payload.schedule_name.strip() if payload.schedule_name else None,
    )
    db.add(group)
    db.flush()
    write_audit(
        db,
        actor=user,
        action="group.created",
        entity_type="group",
        entity_id=group.id,
        new_values={
            "name": group.name,
            "department_id": str(dept.id),
            "schedule_name": group.schedule_name,
        },
    )
    _commit_or_conflict(db, "Группа с таким названием уже существует.")
    return _group_out(db, group)


@router.patch("/groups/{group_id}")
def update_group(
    group_id: uuid.UUID,
    payload: GroupUpdate,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> dict:
    group = db.get(Group, group_id)
    if group is None:
        raise ApiError(status_code=404, code="not_found", message="Группа не найдена.")
    old = {"name": group.name, "schedule_name": group.schedule_name, "is_active": group.is_active}
    if payload.name is not None:
        group.name = payload.name.strip()
    if "schedule_name" in payload.model_fields_set:
        group.schedule_name = payload.schedule_name.strip() if payload.schedule_name else None
    if payload.is_active is not None:
        group.is_active = payload.is_active
    new = {"name": group.name, "schedule_name": group.schedule_name, "is_active": group.is_active}
    write_audit(
        db,
        actor=user,
        action="group.updated",
        entity_type="group",
        entity_id=group.id,
        old_values=old,
        new_values=new,
    )
    _commit_or_conflict(db, "Группа с таким названием или именем в расписании уже существует.")
    return _group_out(db, group)


@router.get("/groups/{group_id}/members")
def list_members(
    group_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> list[dict]:
    assert_group_access(db, user, group_id)
    memberships = (
        db.query(GroupMembership)
        .join(StudentProfile, GroupMembership.student_profile_id == StudentProfile.id)
        .filter(GroupMembership.group_id == group_id, GroupMembership.ended_at.is_(None))
        .order_by(StudentProfile.last_name, StudentProfile.first_name)
        .all()
    )
    return [_member_out(db, membership) for membership in memberships]


@router.post("/groups/{group_id}/members")
def add_member(
    group_id: uuid.UUID,
    payload: MemberCreate,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    _assert_can_manage_group(db, user, group_id)
    if payload.student_profile_id is not None:
        profile = db.get(StudentProfile, payload.student_profile_id)
        if profile is None:
            raise ApiError(
                status_code=404, code="not_found", message="Карточка студента не найдена."
            )
    else:
        if not payload.last_name or not payload.first_name:
            raise ApiError(
                status_code=400, code="bad_request", message="Укажите фамилию и имя студента."
            )
        profile = StudentProfile(
            last_name=payload.last_name.strip(),
            first_name=payload.first_name.strip(),
            middle_name=payload.middle_name.strip() if payload.middle_name else None,
        )
        db.add(profile)
        db.flush()
    active = (
        db.query(GroupMembership)
        .filter_by(student_profile_id=profile.id, ended_at=None)
        .one_or_none()
    )
    if active is not None:
        raise ApiError(status_code=409, code="conflict", message="Студент уже состоит в группе.")
    membership = GroupMembership(group_id=group_id, student_profile_id=profile.id)
    db.add(membership)
    db.flush()
    write_audit(
        db,
        actor=user,
        action="group_membership.created",
        entity_type="group_membership",
        entity_id=membership.id,
        new_values={"group_id": str(group_id), "student_profile_id": str(profile.id)},
    )
    _commit_or_conflict(db, "Студент уже состоит в группе.")
    return _member_out(db, membership)


@router.post("/groups/{group_id}/members/{profile_id}/remove")
def remove_member(
    group_id: uuid.UUID,
    profile_id: uuid.UUID,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    _assert_can_manage_group(db, user, group_id)
    membership = (
        db.query(GroupMembership)
        .filter_by(group_id=group_id, student_profile_id=profile_id, ended_at=None)
        .one_or_none()
    )
    if membership is None:
        raise ApiError(
            status_code=404, code="not_found", message="Студент не состоит в этой группе."
        )
    ended_at = datetime.now(UTC)
    membership.ended_at = ended_at
    _revoke_active(
        db,
        StarostaAssignment,
        actor=user,
        action="starosta.revoked",
        entity_type="starosta_assignment",
        group_id=group_id,
        student_profile_id=profile_id,
    )
    write_audit(
        db,
        actor=user,
        action="group_membership.ended",
        entity_type="group_membership",
        entity_id=membership.id,
        old_values={"ended_at": None},
        new_values={"ended_at": ended_at.isoformat()},
    )
    db.commit()
    return {"status": "ok"}


@router.post("/groups/{group_id}/curator")
def assign_curator(
    group_id: uuid.UUID,
    payload: AssignUserRequest,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> dict:
    group = db.get(Group, group_id)
    if group is None:
        raise ApiError(status_code=404, code="not_found", message="Группа не найдена.")
    target = db.get(User, payload.user_id)
    if target is None or target.role != UserRole.CURATOR:
        raise ApiError(status_code=400, code="bad_request", message="Нужен аккаунт куратора.")
    _revoke_active(
        db,
        CuratorAssignment,
        actor=user,
        action="curator.revoked",
        entity_type="curator_assignment",
        group_id=group.id,
    )
    assignment = CuratorAssignment(
        group_id=group.id, user_id=target.id, assigned_by_user_id=user.id
    )
    db.add(assignment)
    db.flush()
    write_audit(
        db,
        actor=user,
        action="curator.assigned",
        entity_type="curator_assignment",
        entity_id=assignment.id,
        new_values={"group_id": str(group.id), "user_id": str(target.id)},
    )
    _commit_or_conflict(db, "Куратор уже назначен.")
    return {"id": assignment.id, "group_id": group.id, "user_id": target.id}


@router.post("/groups/{group_id}/starosta")
def assign_starosta(
    group_id: uuid.UUID,
    payload: StarostaAssignRequest,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    _assert_can_manage_group(db, user, group_id)
    membership = (
        db.query(GroupMembership)
        .filter_by(group_id=group_id, student_profile_id=payload.student_profile_id, ended_at=None)
        .one_or_none()
    )
    if membership is None:
        raise ApiError(
            status_code=400, code="bad_request", message="Староста должна состоять в этой группе."
        )
    _revoke_active(
        db,
        StarostaAssignment,
        actor=user,
        action="starosta.revoked",
        entity_type="starosta_assignment",
        group_id=group_id,
    )
    _revoke_active(
        db,
        StarostaAssignment,
        actor=user,
        action="starosta.revoked",
        entity_type="starosta_assignment",
        student_profile_id=payload.student_profile_id,
    )
    assignment = StarostaAssignment(
        group_id=group_id,
        student_profile_id=payload.student_profile_id,
        membership_id=membership.id,
        can_mark_attendance=payload.can_mark_attendance,
        can_mark_excused=payload.can_mark_excused,
        can_manage_grades=payload.can_manage_grades,
        assigned_by_user_id=user.id,
    )
    db.add(assignment)
    db.flush()
    write_audit(
        db,
        actor=user,
        action="starosta.assigned",
        entity_type="starosta_assignment",
        entity_id=assignment.id,
        new_values={
            "group_id": str(group_id),
            "student_profile_id": str(payload.student_profile_id),
            "can_mark_attendance": assignment.can_mark_attendance,
            "can_mark_excused": assignment.can_mark_excused,
            "can_manage_grades": assignment.can_manage_grades,
        },
    )
    _commit_or_conflict(db, "Староста уже назначена.")
    return {
        "id": assignment.id,
        "group_id": group_id,
        "student_profile_id": payload.student_profile_id,
        "can_mark_attendance": assignment.can_mark_attendance,
        "can_mark_excused": assignment.can_mark_excused,
        "can_manage_grades": assignment.can_manage_grades,
    }


@router.patch("/groups/{group_id}/starosta")
def update_starosta_permissions(
    group_id: uuid.UUID,
    payload: StarostaPermissionsRequest,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    _assert_can_manage_group(db, user, group_id)
    assignment = (
        db.query(StarostaAssignment).filter_by(group_id=group_id, revoked_at=None).one_or_none()
    )
    if assignment is None:
        raise ApiError(status_code=404, code="not_found", message="Староста не назначена.")
    old = {
        "can_mark_attendance": assignment.can_mark_attendance,
        "can_mark_excused": assignment.can_mark_excused,
        "can_manage_grades": assignment.can_manage_grades,
    }
    assignment.can_mark_attendance = payload.can_mark_attendance
    assignment.can_mark_excused = payload.can_mark_excused
    assignment.can_manage_grades = payload.can_manage_grades
    new = {
        "can_mark_attendance": assignment.can_mark_attendance,
        "can_mark_excused": assignment.can_mark_excused,
        "can_manage_grades": assignment.can_manage_grades,
    }
    write_audit(
        db,
        actor=user,
        action="starosta.permissions_updated",
        entity_type="starosta_assignment",
        entity_id=assignment.id,
        old_values=old,
        new_values=new,
    )
    db.commit()
    return {
        "id": assignment.id,
        "group_id": group_id,
        "student_profile_id": assignment.student_profile_id,
        **new,
    }


@router.post("/groups/{group_id}/starosta/revoke")
def revoke_starosta(
    group_id: uuid.UUID,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    _assert_can_manage_group(db, user, group_id)
    assignment = (
        db.query(StarostaAssignment).filter_by(group_id=group_id, revoked_at=None).one_or_none()
    )
    if assignment is None:
        raise ApiError(status_code=404, code="not_found", message="Староста не назначена.")
    revoked_at = datetime.now(UTC)
    assignment.revoked_at = revoked_at
    write_audit(
        db,
        actor=user,
        action="starosta.revoked",
        entity_type="starosta_assignment",
        entity_id=assignment.id,
        old_values={"revoked_at": None},
        new_values={"revoked_at": revoked_at.isoformat()},
    )
    db.commit()
    return {"status": "ok"}


@router.get("/users")
def list_users(
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> list[dict]:
    users = db.query(User).order_by(User.full_name).all()
    return [_user_out(item) for item in users]


@router.post("/users")
def create_user(
    payload: UserCreate,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> dict:
    email = payload.email.strip().lower()
    username = payload.username.strip().lower() if payload.username else None
    existing = db.query(User).filter(func.lower(User.email) == email).one_or_none()
    if existing is not None:
        raise ApiError(
            status_code=409, code="conflict", message="Аккаунт с таким email уже существует."
        )
    if username and db.query(User).filter(func.lower(User.username) == username).one_or_none():
        raise ApiError(status_code=409, code="conflict", message="Логин уже занят.")
    if payload.student_profile_id is not None:
        if payload.role != UserRole.STUDENT:
            raise ApiError(
                status_code=400,
                code="bad_request",
                message="Карточку можно привязать только к аккаунту студента.",
            )
        profile = db.get(StudentProfile, payload.student_profile_id)
        if profile is None:
            raise ApiError(
                status_code=404, code="not_found", message="Карточка студента не найдена."
            )
        linked = db.query(User).filter_by(student_profile_id=profile.id).one_or_none()
        if linked is not None:
            raise ApiError(
                status_code=409,
                code="conflict",
                message="Карточка уже привязана к другому аккаунту.",
            )
    new_user = User(
        username=username,
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role,
        student_profile_id=payload.student_profile_id,
    )
    db.add(new_user)
    db.flush()
    write_audit(
        db,
        actor=user,
        action="user.created",
        entity_type="user",
        entity_id=new_user.id,
        new_values={
            "email": new_user.email,
            "full_name": new_user.full_name,
            "role": new_user.role.value,
            "student_profile_id": str(new_user.student_profile_id)
            if new_user.student_profile_id
            else None,
        },
    )
    _commit_or_conflict(db, "Аккаунт с таким email уже существует.")
    return _user_out(new_user)


@router.post("/users/{user_id}/block")
def block_user(
    user_id: uuid.UUID,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> dict:
    target = db.get(User, user_id)
    if target is None:
        raise ApiError(status_code=404, code="not_found", message="Аккаунт не найден.")
    if target.id == user.id or target.role == UserRole.OWNER:
        raise ApiError(
            status_code=400, code="bad_request", message="Нельзя заблокировать владельца."
        )
    target.is_blocked = True
    target.blocked_at = datetime.now(UTC)
    write_audit(
        db,
        actor=user,
        action="user.blocked",
        entity_type="user",
        entity_id=target.id,
        old_values={"is_blocked": False},
        new_values={"is_blocked": True},
    )
    db.commit()
    return _user_out(target)


@router.post("/users/{user_id}/unblock")
def unblock_user(
    user_id: uuid.UUID,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> dict:
    target = db.get(User, user_id)
    if target is None:
        raise ApiError(status_code=404, code="not_found", message="Аккаунт не найден.")
    target.is_blocked = False
    target.blocked_at = None
    write_audit(
        db,
        actor=user,
        action="user.unblocked",
        entity_type="user",
        entity_id=target.id,
        old_values={"is_blocked": True},
        new_values={"is_blocked": False},
    )
    db.commit()
    return _user_out(target)


@router.post("/users/{user_id}/link-profile")
def link_profile(
    user_id: uuid.UUID,
    payload: LinkProfileRequest,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> dict:
    target = db.get(User, user_id)
    if target is None:
        raise ApiError(status_code=404, code="not_found", message="Аккаунт не найден.")
    if target.role != UserRole.STUDENT:
        raise ApiError(
            status_code=400,
            code="bad_request",
            message="Карточку можно привязать только к аккаунту студента.",
        )
    profile = db.get(StudentProfile, payload.student_profile_id)
    if profile is None:
        raise ApiError(status_code=404, code="not_found", message="Карточка студента не найдена.")
    linked = db.query(User).filter_by(student_profile_id=profile.id).one_or_none()
    if linked is not None and linked.id != target.id:
        raise ApiError(
            status_code=409, code="conflict", message="Карточка уже привязана к другому аккаунту."
        )
    old = {
        "student_profile_id": str(target.student_profile_id) if target.student_profile_id else None
    }
    target.student_profile_id = profile.id
    write_audit(
        db,
        actor=user,
        action="user.profile_linked",
        entity_type="user",
        entity_id=target.id,
        old_values=old,
        new_values={"student_profile_id": str(profile.id)},
    )
    _commit_or_conflict(db, "Карточка уже привязана к другому аккаунту.")
    return _user_out(target)
