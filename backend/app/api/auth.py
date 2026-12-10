from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

import redis
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..core.audit import write_audit
from ..core.auth import (
    accessible_department_ids,
    accessible_group_ids,
    active_starosta_assignment,
    get_current_user,
    get_db_session,
    get_redis,
    require_csrf,
)
from ..core.errors import ApiError
from ..core.invites import hash_invite_code, invite_status
from ..core.rate_limit import assert_not_rate_limited, clear_failures, record_failure
from ..core.security import hash_password, verify_password
from ..core.sessions import create_session, delete_session
from ..models import (
    CuratorAssignment,
    Group,
    GroupMembership,
    Invite,
    InviteRole,
    StarostaAssignment,
    StudentProfile,
    User,
    UserRole,
)

router = APIRouter(tags=["auth"])


class LoginRequest(BaseModel):
    login: str | None = Field(default=None, min_length=3, max_length=255)
    email: str | None = Field(default=None, min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)

    @model_validator(mode="after")
    def require_identifier(self) -> LoginRequest:
        if not (self.login or self.email):
            raise ValueError("Укажите логин.")
        return self


class RegisterRequest(BaseModel):
    code: str = Field(min_length=6, max_length=64)
    username: str = Field(min_length=3, max_length=64)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=255)


class UserOut(BaseModel):
    id: uuid.UUID
    username: str | None
    email: str
    full_name: str
    role: UserRole
    effective_role: str
    student_profile_id: uuid.UUID | None
    group_ids: list[uuid.UUID]
    department_ids: list[uuid.UUID]
    primary_group_id: uuid.UUID | None
    primary_group_name: str | None
    primary_schedule_name: str | None
    is_starosta: bool
    starosta_permissions: dict[str, bool] | None


class LoginResponse(BaseModel):
    user: UserOut
    csrf_token: str


def _primary_group(db: Session, group_ids: set[uuid.UUID]) -> Group | None:
    if not group_ids:
        return None
    groups = (
        db.query(Group)
        .filter(Group.id.in_(group_ids), Group.is_active.is_(True))
        .order_by(Group.name)
        .all()
    )
    if not groups:
        return None
    return sorted(groups, key=lambda group: (group.schedule_name is None, group.name))[0]


def _user_out(db: Session, user: User) -> UserOut:
    assignment = active_starosta_assignment(db, user)
    permissions = None
    if assignment is not None:
        permissions = {
            "can_mark_attendance": assignment.can_mark_attendance,
            "can_mark_excused": assignment.can_mark_excused,
            "can_manage_grades": assignment.can_manage_grades,
        }
    group_ids = accessible_group_ids(db, user)
    primary_group = _primary_group(db, group_ids)
    return UserOut(
        id=user.id,
        username=user.username,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        effective_role="starosta" if assignment is not None else user.role.value,
        student_profile_id=user.student_profile_id,
        group_ids=sorted(group_ids),
        department_ids=sorted(accessible_department_ids(db, user)),
        primary_group_id=primary_group.id if primary_group else None,
        primary_group_name=primary_group.name if primary_group else None,
        primary_schedule_name=primary_group.schedule_name if primary_group else None,
        is_starosta=assignment is not None,
        starosta_permissions=permissions,
    )


_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,64}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _session_response(
    db: Session,
    user: User,
    response: Response,
    redis_client: redis.Redis,
    settings: Settings,
) -> LoginResponse:
    session_id, csrf_token = create_session(redis_client, user.id, settings.session_ttl_seconds)
    secure = settings.is_production
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_id,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        max_age=settings.session_ttl_seconds,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )
    return LoginResponse(user=_user_out(db, user), csrf_token=csrf_token)


def _profile_for_invite(
    db: Session, invite: Invite
) -> tuple[StudentProfile, GroupMembership]:
    row = (
        db.query(GroupMembership, StudentProfile)
        .join(StudentProfile, GroupMembership.student_profile_id == StudentProfile.id)
        .filter(
            GroupMembership.group_id == invite.group_id,
            GroupMembership.ended_at.is_(None),
            func.lower(StudentProfile.last_name) == invite.last_name.lower(),
            func.lower(StudentProfile.first_name) == invite.first_name.lower(),
        )
        .first()
    )
    if row is not None:
        membership, profile = row
        if db.query(User).filter_by(student_profile_id=profile.id).one_or_none() is not None:
            raise ApiError(
                status_code=409,
                code="conflict",
                message="У этого студента уже есть аккаунт. Обратитесь к администратору.",
            )
        return profile, membership
    profile = StudentProfile(
        last_name=invite.last_name,
        first_name=invite.first_name,
        middle_name=invite.middle_name,
    )
    db.add(profile)
    db.flush()
    membership = GroupMembership(group_id=invite.group_id, student_profile_id=profile.id)
    db.add(membership)
    db.flush()
    return profile, membership


def _revoke_assignments(
    db: Session, model, actor: User, action: str, entity_type: str, **filters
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


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session),
    redis_client: redis.Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
    identifier = (payload.login or payload.email or "").strip().lower()
    rate_key = _client_key(request) + ":" + identifier
    assert_not_rate_limited(
        redis_client,
        "login",
        rate_key,
        settings.login_max_failures,
        "Слишком много попыток входа. Попробуйте позже.",
    )
    user = (
        db.query(User)
        .filter(
            or_(
                func.lower(User.username) == identifier,
                func.lower(User.email) == identifier,
            )
        )
        .one_or_none()
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        record_failure(redis_client, "login", rate_key, settings.login_failure_window_seconds)
        raise ApiError(
            status_code=401,
            code="invalid_credentials",
            message="Неверный логин или пароль.",
        )
    if user.is_blocked:
        record_failure(redis_client, "login", rate_key, settings.login_failure_window_seconds)
        raise ApiError(status_code=403, code="account_blocked", message="Аккаунт заблокирован.")
    clear_failures(redis_client, "login", rate_key)
    return _session_response(db, user, response, redis_client, settings)


@router.post("/register", response_model=LoginResponse, status_code=201)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session),
    redis_client: redis.Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
    username = payload.username.strip().lower()
    email = payload.email.strip().lower()
    if not _USERNAME_RE.match(username):
        raise ApiError(
            status_code=400,
            code="bad_request",
            message="Логин: 3–64 символа, латинские буквы, цифры, точка, дефис или подчёркивание.",
        )
    if not _EMAIL_RE.match(email):
        raise ApiError(status_code=400, code="bad_request", message="Укажите корректный email.")
    rate_key = _client_key(request)
    assert_not_rate_limited(
        redis_client,
        "invite",
        rate_key,
        settings.invite_max_failures,
        "Слишком много попыток ввода кода. Попробуйте позже.",
    )
    invite = db.query(Invite).filter_by(code_hash=hash_invite_code(payload.code)).one_or_none()
    if invite is None:
        record_failure(redis_client, "invite", rate_key, settings.invite_failure_window_seconds)
        raise ApiError(
            status_code=404,
            code="invite_not_found",
            message="Код приглашения не найден.",
        )
    status = invite_status(invite)
    if status != "active":
        record_failure(redis_client, "invite", rate_key, settings.invite_failure_window_seconds)
        errors = {
            "used": (409, "invite_used", "Код уже использован."),
            "expired": (410, "invite_expired", "Код истёк."),
            "revoked": (409, "invite_revoked", "Код отозван."),
        }
        status_code, code, message = errors[status]
        raise ApiError(status_code=status_code, code=code, message=message)
    if invite.email and invite.email.lower() != email:
        record_failure(redis_client, "invite", rate_key, settings.invite_failure_window_seconds)
        raise ApiError(
            status_code=400,
            code="invite_email_mismatch",
            message="Email не совпадает с email в приглашении.",
        )
    if db.query(User).filter(func.lower(User.username) == username).one_or_none():
        raise ApiError(status_code=409, code="conflict", message="Логин уже занят.")
    if db.query(User).filter(func.lower(User.email) == email).one_or_none():
        raise ApiError(
            status_code=409,
            code="conflict",
            message="Аккаунт с таким email уже существует.",
        )
    role = UserRole.CURATOR if invite.role == InviteRole.CURATOR else UserRole.STUDENT
    user = User(
        username=username,
        email=email,
        full_name=invite.full_name,
        password_hash=hash_password(payload.password),
        role=role,
    )
    db.add(user)
    db.flush()
    if invite.role == InviteRole.CURATOR:
        _revoke_assignments(
            db,
            CuratorAssignment,
            user,
            "curator.revoked",
            "curator_assignment",
            group_id=invite.group_id,
        )
        assignment = CuratorAssignment(
            group_id=invite.group_id,
            user_id=user.id,
            assigned_by_user_id=invite.created_by_user_id,
        )
        db.add(assignment)
        db.flush()
        write_audit(
            db,
            actor=user,
            action="curator.assigned",
            entity_type="curator_assignment",
            entity_id=assignment.id,
            new_values={
                "group_id": str(invite.group_id),
                "user_id": str(user.id),
                "invite_id": str(invite.id),
            },
        )
    else:
        profile, membership = _profile_for_invite(db, invite)
        user.student_profile_id = profile.id
        db.flush()
        if invite.role == InviteRole.STAROSTA:
            _revoke_assignments(
                db,
                StarostaAssignment,
                user,
                "starosta.revoked",
                "starosta_assignment",
                group_id=invite.group_id,
            )
            assignment = StarostaAssignment(
                group_id=invite.group_id,
                student_profile_id=profile.id,
                membership_id=membership.id,
                can_mark_attendance=True,
                can_mark_excused=True,
                can_manage_grades=False,
                assigned_by_user_id=invite.created_by_user_id,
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
                    "group_id": str(invite.group_id),
                    "student_profile_id": str(profile.id),
                    "invite_id": str(invite.id),
                },
            )
    invite.used_at = datetime.now(UTC)
    invite.used_by_user_id = user.id
    write_audit(
        db,
        actor=user,
        action="invite.used",
        entity_type="invite",
        entity_id=invite.id,
        old_values={"status": "active"},
        new_values={
            "status": "used",
            "user_id": str(user.id),
            "role": invite.role.value,
            "group_id": str(invite.group_id),
        },
    )
    write_audit(
        db,
        actor=user,
        action="user.registered",
        entity_type="user",
        entity_id=user.id,
        new_values={
            "username": username,
            "email": email,
            "role": role.value,
            "invite_role": invite.role.value,
            "group_id": str(invite.group_id),
        },
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(
            status_code=409,
            code="conflict",
            message="Логин или email уже занят.",
        ) from None
    clear_failures(redis_client, "invite", rate_key)
    return _session_response(db, user, response, redis_client, settings)


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    csrf_ok: None = Depends(require_csrf),
    redis_client: redis.Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    delete_session(redis_client, request.cookies.get(settings.session_cookie_name))
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    response.delete_cookie(key=settings.csrf_cookie_name, path="/")
    return {"status": "ok"}


@router.get("/me", response_model=UserOut)
def me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> UserOut:
    return _user_out(db, user)