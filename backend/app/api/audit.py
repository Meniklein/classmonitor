from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..core.auth import get_db_session, require_role
from ..models import AuditLog, User, UserRole

router = APIRouter(tags=["audit"])


@router.get("/audit")
def list_audit(
    limit: int = Query(default=100, ge=1, le=200),
    user: User = Depends(require_role(UserRole.OWNER)),
    db: Session = Depends(get_db_session),
) -> list[dict]:
    rows = (
        db.query(AuditLog, User.full_name)
        .outerjoin(User, AuditLog.actor_user_id == User.id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": log.id,
            "actor_user_id": log.actor_user_id,
            "actor_name": actor_name,
            "action": log.action,
            "entity_type": log.entity_type,
            "entity_id": log.entity_id,
            "old_values": log.old_values,
            "new_values": log.new_values,
            "created_at": log.created_at.isoformat(),
        }
        for log, actor_name in rows
    ]
