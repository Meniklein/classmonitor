from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..core.audit import write_audit
from ..core.auth import get_current_user, get_db_session, require_csrf
from ..core.errors import ApiError
from ..core.invites import (
    can_create_invite,
    generate_invite_code,
    hash_invite_code,
    invite_code_prefix,
    invite_status,
)
from ..models import Group, GroupMembership, Invite, InviteRole, StudentProfile, User, UserRole

router = APIRouter(tags=["invites"])
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_STATUS_LABELS = {
    "active": "активен",
    "used": "использован",
    "expired": "истёк",
    "revoked": "отозван",
}


class InviteCreate(BaseModel):
    role: InviteRole
    group_id: uuid.UUID
    last_name: str = Field(min_length=1, max_length=100)
    first_name: str = Field(min_length=1, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=255)
    expires_in_days: int | None = Field(default=None, ge=1, le=30)


def _invite_out(invite: Invite, code: str | None = None) -> dict:
    status = invite_status(invite)
    result = {
        "id": invite.id,
        "code_prefix": invite.code_prefix,
        "role": invite.role,
        "group_id": invite.group_id,
        "group_name": invite.group.name if invite.group else None,
        "schedule_name": invite.group.schedule_name if invite.group else None,
        "last_name": invite.last_name,
        "first_name": invite.first_name,
        "middle_name": invite.middle_name,
        "full_name": invite.full_name,
        "email": invite.email,
        "status": status,
        "status_label": _STATUS_LABELS[status],
        "created_by_user_id": invite.created_by_user_id,
        "created_at": invite.created_at.isoformat() if invite.created_at else None,
        "expires_at": invite.expires_at.isoformat(),
        "used_at": invite.used_at.isoformat() if invite.used_at else None,
        "used_by_user_id": invite.used_by_user_id,
        "revoked_at": invite.revoked_at.isoformat() if invite.revoked_at else None,
    }
    if code is not None:
        result["code"] = code
    return result


def _linked_profile_exists(db: Session, payload: InviteCreate) -> bool:
    return (
        db.query(User.id)
        .join(StudentProfile, User.student_profile_id == StudentProfile.id)
        .join(GroupMembership, GroupMembership.student_profile_id == StudentProfile.id)
        .filter(
            GroupMembership.group_id == payload.group_id,
            GroupMembership.ended_at.is_(None),
            func.lower(StudentProfile.last_name) == payload.last_name.strip().lower(),
            func.lower(StudentProfile.first_name) == payload.first_name.strip().lower(),
        )
        .first()
        is not None
    )



@router.post("/invites", status_code=201)
def create_invite(
    payload: InviteCreate,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    group = db.get(Group, payload.group_id)
    if group is None or not group.is_active:
        raise ApiError(status_code=404, code="not_found", message="Группа не найдена.")
    if not can_create_invite(db, user, payload.role, group.id):
        raise ApiError(
            status_code=403,
            code="forbidden",
            message="Нет прав создавать приглашение этой роли для выбранной группы.",
        )
    email = payload.email.strip().lower() if payload.email else None
    if payload.role == InviteRole.CURATOR and not email:
        raise ApiError(status_code=400, code="bad_request", message="Для куратора укажите email.")
    if email and not _EMAIL_RE.match(email):
        raise ApiError(status_code=400, code="bad_request", message="Укажите корректный email.")
    if email and db.query(User).filter(func.lower(User.email) == email).one_or_none():
        raise ApiError(
            status_code=409,
            code="conflict",
            message="Аккаунт с таким email уже существует.",
        )
    if payload.role in (InviteRole.STAROSTA, InviteRole.STUDENT) and _linked_profile_exists(
        db, payload
    ):
        raise ApiError(
            status_code=409,
            code="conflict",
            message="У этого студента уже есть аккаунт. Восстановление выполняет администратор.",
        )
    now = datetime.now(UTC)
    duplicate = db.query(Invite).filter(
        Invite.role == payload.role,
        Invite.group_id == group.id,
        func.lower(Invite.last_name) == payload.last_name.strip().lower(),
        func.lower(Invite.first_name) == payload.first_name.strip().lower(),
        Invite.used_at.is_(None),
        Invite.revoked_at.is_(None),
        Invite.expires_at > now,
    )
    if email:
        duplicate = duplicate.filter(func.lower(Invite.email) == email)
    if duplicate.first() is not None:
        raise ApiError(
            status_code=409,
            code="invite_already_active",
            message="Для этого человека уже есть активный код. Отзовите его перед выпуском нового.",
        )
    code = generate_invite_code()
    while db.query(Invite).filter_by(code_hash=hash_invite_code(code)).one_or_none():
        code = generate_invite_code()
    invite = Invite(
        code_hash=hash_invite_code(code),
        code_prefix=invite_code_prefix(code),
        role=payload.role,
        group_id=group.id,
        last_name=payload.last_name.strip(),
        first_name=payload.first_name.strip(),
        middle_name=payload.middle_name.strip() if payload.middle_name else None,
        email=email,
        created_by_user_id=user.id,
        expires_at=now + timedelta(days=payload.expires_in_days or settings.invite_ttl_days),
    )
    db.add(invite)
    db.flush()
    write_audit(
        db,
        actor=user,
        action="invite.created",
        entity_type="invite",
        entity_id=invite.id,
        new_values={
            "role": invite.role.value,
            "group_id": str(group.id),
            "full_name": invite.full_name,
            "email": email,
            "code_prefix": invite.code_prefix,
            "expires_at": invite.expires_at.isoformat(),
        },
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(
            status_code=409,
            code="conflict",
            message="Не удалось создать код. Повторите попытку.",
        ) from None
    return _invite_out(invite, code=code)


@router.get("/invites")
def list_invites(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> list[dict]:
    query = db.query(Invite).join(Group, Invite.group_id == Group.id)
    if user.role != UserRole.OWNER:
        query = query.filter(Invite.created_by_user_id == user.id)
    invites = query.order_by(Invite.created_at.desc()).limit(200).all()
    return [_invite_out(invite) for invite in invites]


@router.post("/invites/{invite_id}/revoke")
def revoke_invite(
    invite_id: uuid.UUID,
    csrf_ok: None = Depends(require_csrf),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    invite = db.get(Invite, invite_id)
    if invite is None:
        raise ApiError(
            status_code=404,
            code="invite_not_found",
            message="Код приглашения не найден.",
        )
    if user.role != UserRole.OWNER and invite.created_by_user_id != user.id:
        raise ApiError(status_code=403, code="forbidden", message="Недостаточно прав.")
    status = invite_status(invite)
    if status != "active":
        messages = {
            "used": "Код уже использован.",
            "expired": "Код истёк.",
            "revoked": "Код уже отозван.",
        }
        raise ApiError(status_code=409, code=f"invite_{status}", message=messages[status])
    revoked_at = datetime.now(UTC)
    invite.revoked_at = revoked_at
    invite.revoked_by_user_id = user.id
    write_audit(
        db,
        actor=user,
        action="invite.revoked",
        entity_type="invite",
        entity_id=invite.id,
        old_values={"status": "active"},
        new_values={"status": "revoked", "revoked_at": revoked_at.isoformat()},
    )
    db.commit()
    return _invite_out(invite)
