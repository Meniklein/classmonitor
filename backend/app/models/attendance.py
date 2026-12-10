from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import Enum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import (
    Enum as SQLEnum,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, UUIDMixin
from .org import Group, StudentProfile
from .users import User


class AttendanceStatus(str, Enum):
    PRESENT = "present"
    LATE = "late"
    EXCUSED = "excused"
    UNEXCUSED = "unexcused"


class AttendanceLesson(Base, UUIDMixin, TimestampMixin):
    """Отметка одной пары.

    Пока записи нет, пара имеет состояние «Не отмечено». Предмет, номер,
    время и часы хранятся снимком на момент сохранения, поэтому поздняя
    замена в расписании не переписывает историю журнала.
    """

    __tablename__ = "attendance_lessons"
    __table_args__ = (
        UniqueConstraint(
            "group_id",
            "date",
            "lesson_number",
            name="uq_attendance_lesson_group_date_number",
        ),
        CheckConstraint("lesson_number > 0", name="ck_attendance_lesson_number_positive"),
        CheckConstraint("hours > 0", name="ck_attendance_lesson_hours_positive"),
        CheckConstraint("version >= 1", name="ck_attendance_lesson_version_positive"),
        CheckConstraint(
            "week_parity IS NULL OR week_parity IN ('even', 'odd')",
            name="ck_attendance_lesson_week_parity",
        ),
        Index("ix_attendance_lessons_group_date", "group_id", "date"),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    week_parity: Mapped[str | None] = mapped_column(String(4), nullable=True)
    lesson_number: Mapped[int] = mapped_column(Integer, nullable=False)
    display_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    lesson_time: Mapped[str | None] = mapped_column(String(50), nullable=True)
    hours: Mapped[int] = mapped_column(Integer, default=2, server_default="2", nullable=False)
    schedule_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    schedule_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    is_cancelled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    marked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    group: Mapped[Group] = relationship("Group")
    marked_by: Mapped[User | None] = relationship("User")
    entries: Mapped[list[AttendanceEntry]] = relationship(
        "AttendanceEntry",
        back_populates="lesson",
        cascade="all, delete-orphan",
    )
    changes: Mapped[list[AttendanceChange]] = relationship(
        "AttendanceChange",
        back_populates="lesson",
        cascade="all, delete-orphan",
    )


class AttendanceEntry(Base, UUIDMixin, TimestampMixin):
    """Индивидуальная запись студента по отмеченной паре."""

    __tablename__ = "attendance_entries"
    __table_args__ = (
        UniqueConstraint(
            "lesson_id",
            "student_profile_id",
            name="uq_attendance_entry_lesson_student",
        ),
        CheckConstraint("missed_hours >= 0", name="ck_attendance_entry_missed_hours"),
        Index("ix_attendance_entries_student", "student_profile_id"),
    )

    lesson_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("attendance_lessons.id", ondelete="CASCADE"), nullable=False
    )
    student_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[AttendanceStatus] = mapped_column(
        SQLEnum(AttendanceStatus, name="attendance_status", native_enum=False),
        nullable=False,
    )
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    missed_hours: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    lesson: Mapped[AttendanceLesson] = relationship(
        "AttendanceLesson", back_populates="entries"
    )
    student_profile: Mapped[StudentProfile] = relationship("StudentProfile")


class AttendanceChange(Base, UUIDMixin):
    """История сохранения и исправлений журнала: автор, время, старое и новое значения."""

    __tablename__ = "attendance_changes"
    __table_args__ = (
        Index("ix_attendance_changes_lesson_created", "lesson_id", "created_at"),
        Index("ix_attendance_changes_entry", "entry_id"),
        Index("ix_attendance_changes_student", "student_profile_id"),
    )

    lesson_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("attendance_lessons.id", ondelete="CASCADE"), nullable=False
    )
    entry_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("attendance_entries.id", ondelete="SET NULL"), nullable=True
    )
    student_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="SET NULL"), nullable=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    old_values: Mapped[dict | None] = mapped_column(
        JSONB().with_variant(JSON(), "sqlite"), nullable=True
    )
    new_values: Mapped[dict | None] = mapped_column(
        JSONB().with_variant(JSON(), "sqlite"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    lesson: Mapped[AttendanceLesson] = relationship(
        "AttendanceLesson", back_populates="changes"
    )
    entry: Mapped[AttendanceEntry | None] = relationship("AttendanceEntry")
    student_profile: Mapped[StudentProfile | None] = relationship("StudentProfile")
    actor: Mapped[User | None] = relationship("User")