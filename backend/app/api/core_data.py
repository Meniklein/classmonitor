from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..core.auth import assert_group_access, assert_student_access, get_current_user, get_db_session
from ..models import User

router = APIRouter(tags=["core"])


@router.get("/groups/{group_id}")
def get_group(
    group_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    group = assert_group_access(db, user, group_id)
    return {
        "id": group.id,
        "name": group.name,
        "schedule_name": group.schedule_name,
        "department_id": group.department_id,
        "is_active": group.is_active,
    }


@router.get("/students/{profile_id}")
def get_student_profile(
    profile_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db_session),
) -> dict:
    profile = assert_student_access(db, user, profile_id)
    return {
        "id": profile.id,
        "last_name": profile.last_name,
        "first_name": profile.first_name,
        "middle_name": profile.middle_name,
        "full_name": profile.full_name,
    }