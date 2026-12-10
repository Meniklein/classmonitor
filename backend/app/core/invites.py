from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from ..models import CuratorAssignment, Invite, InviteRole, User, UserRole
from .auth import active_starosta_assignment

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_invite_code() -> str:
    groups = ["".join(secrets.choice(_CODE_ALPHABET) for _ in range(4)) for _ in range(3)]
    return "CM-" + "-".join(groups)


def normalize_invite_code(code: str) -> str:
    return "".join(char for char in code.upper() if char.isalnum())


def hash_invite_code(code: str) -> str:
    return hashlib.sha256(normalize_invite_code(code).encode("utf-8")).hexdigest()


def invite_code_prefix(code: str) -> str:
    normalized = normalize_invite_code(code)
    return normalized[:6] + "…" if len(normalized) > 6 else normalized


def invite_status(invite: Invite, now: datetime | None = None) -> str:
    if invite.used_at is not None:
        return "used"
    if invite.revoked_at is not None:
        return "revoked"
    current = now or datetime.now(UTC)
    expires_at = invite.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= current:
        return "expired"
    return "active"


def can_create_invite(
    db: Session, user: User, role: InviteRole, group_id: uuid.UUID
) -> bool:
    """Строгая цепочка: owner -> curator -> starosta -> student."""
    if role == InviteRole.CURATOR:
        return user.role == UserRole.OWNER
    if role == InviteRole.STAROSTA:
        return user.role == UserRole.CURATOR and (
            db.query(CuratorAssignment)
            .filter_by(user_id=user.id, group_id=group_id, revoked_at=None)
            .one_or_none()
            is not None
        )
    assignment = active_starosta_assignment(db, user)
    return (
        user.role == UserRole.STUDENT
        and assignment is not None
        and assignment.group_id == group_id
    )
