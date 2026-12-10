from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, text
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, UUIDMixin
from .org import Group, StudentProfile


class UserRole(str, Enum):
    OWNER = "owner"
    DEPARTMENT_HEAD = "department_head"
    CURATOR = "curator"
    STUDENT = "student"


class User(Base, UUIDMixin, TimestampMixin):
    """Аккаунт. Староста — не роль, а назначение на аккаунт студента (StarostaAssignment)."""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[UserRole] = mapped_column(
        SQLEnum(UserRole, name="user_role", native_enum=False), nullable=False
    )
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    student_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="SET NULL"), unique=True, nullable=True
    )

    student_profile: Mapped[StudentProfile | None] = relationship("StudentProfile", uselist=False)


class DepartmentHeadAssignment(Base, UUIDMixin, TimestampMixin):
    """Заведующий отделением. Активна, пока `revoked_at` пуст."""

    __tablename__ = "department_head_assignments"
    __table_args__ = (
        Index(
            "uq_head_active_department",
            "department_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
            sqlite_where=text("revoked_at IS NULL"),
        ),
        Index(
            "uq_head_active_user",
            "user_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
            sqlite_where=text("revoked_at IS NULL"),
        ),
    )

    department_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    assigned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class CuratorAssignment(Base, UUIDMixin, TimestampMixin):
    """Куратор группы. Один активный куратор на группу; куратор может вести несколько групп."""

    __tablename__ = "curator_assignments"
    __table_args__ = (
        Index(
            "uq_curator_active_group",
            "group_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
            sqlite_where=text("revoked_at IS NULL"),
        ),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    assigned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    group: Mapped[Group] = relationship("Group")


class StarostaAssignment(Base, UUIDMixin, TimestampMixin):
    """Староста группы. Одна активная на группу. Разрешения настраиваются отдельно."""

    __tablename__ = "starosta_assignments"
    __table_args__ = (
        Index(
            "uq_starosta_active_group",
            "group_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
            sqlite_where=text("revoked_at IS NULL"),
        ),
        Index(
            "uq_starosta_active_student",
            "student_profile_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
            sqlite_where=text("revoked_at IS NULL"),
        ),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    student_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    membership_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("group_memberships.id", ondelete="CASCADE"), nullable=True
    )
    can_mark_attendance: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_mark_excused: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    can_manage_grades: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    assigned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    group: Mapped[Group] = relationship("Group")
    student_profile: Mapped[StudentProfile] = relationship("StudentProfile")


class InviteRole(str, Enum):
    CURATOR = "curator"
    STAROSTA = "starosta"
    STUDENT = "student"


class Invite(Base, UUIDMixin, TimestampMixin):
    """Одноразовое приглашение. Открытый код не хранится, только SHA-256 hash и префикс."""

    __tablename__ = "invites"
    __table_args__ = (
        Index("ix_invites_group_role", "group_id", "role"),
        Index("ix_invites_creator_created", "created_by_user_id", "created_at"),
        Index("ix_invites_expires_at", "expires_at"),
    )

    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    code_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    role: Mapped[InviteRole] = mapped_column(
        SQLEnum(InviteRole, name="invite_role", native_enum=False), nullable=False
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    middle_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    group: Mapped[Group] = relationship("Group")
    creator: Mapped[User | None] = relationship("User", foreign_keys=[created_by_user_id])
    used_by: Mapped[User | None] = relationship("User", foreign_keys=[used_by_user_id])

    @property
    def full_name(self) -> str:
        return " ".join(
            part for part in (self.last_name, self.first_name, self.middle_name) if part
        )