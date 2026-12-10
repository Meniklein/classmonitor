from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from ..models import AuditLog, User


def write_audit(
    db: Session,
    *,
    actor: User,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    old_values: dict | None = None,
    new_values: dict | None = None,
) -> AuditLog:
    """Записать событие в неизменяемый журнал аудита. Коммит делает вызывающий код."""

    log = AuditLog(
        actor_user_id=actor.id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        old_values=old_values,
        new_values=new_values,
    )
    db.add(log)
    return log
