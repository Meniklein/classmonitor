from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    AuditLog,
    Base,
    CuratorAssignment,
    Department,
    Group,
    GroupMembership,
    StarostaAssignment,
    StudentProfile,
    User,
    UserRole,
)


@pytest.fixture()
def session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    db = factory()
    try:
        yield db
    finally:
        db.close()


def _org(session: Session):
    dept = Department(name="Информационные технологии", code="IT")
    group = Group(name="Ф-202", department=dept)
    profile = StudentProfile(last_name="Лапин", first_name="Михаил")
    session.add_all([dept, group, profile])
    session.commit()
    return dept, group, profile


def test_profile_exists_without_account(session: Session) -> None:
    _dept, _group, profile = _org(session)
    assert profile.id is not None
    assert session.query(User).filter_by(student_profile_id=profile.id).one_or_none() is None


def test_duplicate_email_rejected(session: Session) -> None:
    session.add(User(email="a@example.test", full_name="A", role=UserRole.CURATOR))
    session.commit()
    session.add(User(email="a@example.test", full_name="B", role=UserRole.CURATOR))
    with pytest.raises(IntegrityError):
        session.commit()


def test_active_membership_unique_then_rejoin_after_end(session: Session) -> None:
    _dept, group, profile = _org(session)
    first = GroupMembership(group_id=group.id, student_profile_id=profile.id)
    session.add(first)
    session.commit()
    session.add(GroupMembership(group_id=group.id, student_profile_id=profile.id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    first.ended_at = datetime.now(UTC)
    session.commit()
    session.add(GroupMembership(group_id=group.id, student_profile_id=profile.id))
    session.commit()


def test_one_active_curator_per_group_then_revoke(session: Session) -> None:
    _dept, group, _profile = _org(session)
    first_user = User(email="c1@example.test", full_name="Куратор 1", role=UserRole.CURATOR)
    second_user = User(email="c2@example.test", full_name="Куратор 2", role=UserRole.CURATOR)
    session.add_all([first_user, second_user])
    session.commit()
    first = CuratorAssignment(group_id=group.id, user_id=first_user.id)
    session.add(first)
    session.commit()
    session.add(CuratorAssignment(group_id=group.id, user_id=second_user.id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    first.revoked_at = datetime.now(UTC)
    session.commit()
    session.add(CuratorAssignment(group_id=group.id, user_id=second_user.id))
    session.commit()


def test_starosta_permissions_and_revoke(session: Session) -> None:
    _dept, group, profile = _org(session)
    other = StudentProfile(last_name="Петрова", first_name="Анна")
    session.add(other)
    session.commit()
    membership = GroupMembership(group_id=group.id, student_profile_id=profile.id)
    session.add(membership)
    session.commit()
    first = StarostaAssignment(
        group_id=group.id,
        student_profile_id=profile.id,
        membership_id=membership.id,
        can_mark_attendance=True,
        can_mark_excused=True,
        can_manage_grades=False,
    )
    session.add(first)
    session.commit()
    assert first.can_mark_attendance is True
    assert first.can_manage_grades is False
    session.add(StarostaAssignment(group_id=group.id, student_profile_id=other.id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    first.revoked_at = datetime.now(UTC)
    session.commit()
    session.add(StarostaAssignment(group_id=group.id, student_profile_id=other.id))
    session.commit()


def test_audit_log_stores_old_and_new_values(session: Session) -> None:
    actor = User(email="owner@example.test", full_name="Владелец", role=UserRole.OWNER)
    session.add(actor)
    session.commit()
    log = AuditLog(
        actor_user_id=actor.id,
        action="user.blocked",
        entity_type="user",
        entity_id=actor.id,
        old_values={"is_blocked": False},
        new_values={"is_blocked": True},
    )
    session.add(log)
    session.commit()
    assert log.new_values == {"is_blocked": True}