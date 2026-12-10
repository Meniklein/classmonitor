from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, UUIDMixin
from .org import Group, StudentProfile
from .users import User


class Grade(Base, UUIDMixin, TimestampMixin):
    """Оценка студента, внесённая вручную.

    Шкала — целое число от 1 до 5. Предмет хранится текстом: справочника
    предметов в первой веб-версии нет, куратор или староста с разрешением
    вводит название вручную.
    """

    __tablename__ = "grades"
    __table_args__ = (
        CheckConstraint(
            "value >= 1 AND value <= 5 AND value = CAST(value AS INTEGER)",
            name="ck_grade_value_scale",
        ),
        Index("ix_grades_group_date", "group_id", "date"),
        Index("ix_grades_student_date", "student_profile_id", "date"),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    student_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    group: Mapped[Group] = relationship("Group")
    student_profile: Mapped[StudentProfile] = relationship("StudentProfile")
    created_by: Mapped[User | None] = relationship("User", foreign_keys=[created_by_user_id])
    updated_by: Mapped[User | None] = relationship("User", foreign_keys=[updated_by_user_id])
    changes: Mapped[list[GradeChange]] = relationship(
        "GradeChange",
        back_populates="grade",
        cascade="all, delete-orphan",
    )


class GradeChange(Base, UUIDMixin):
    """История создания и исправлений оценки: автор, время, старое и новое значения."""

    __tablename__ = "grade_changes"
    __table_args__ = (
        Index("ix_grade_changes_grade_created", "grade_id", "created_at"),
        Index("ix_grade_changes_student", "student_profile_id"),
    )

    grade_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("grades.id", ondelete="CASCADE"), nullable=False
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

    grade: Mapped[Grade] = relationship("Grade", back_populates="changes")
    student_profile: Mapped[StudentProfile | None] = relationship("StudentProfile")
    actor: Mapped[User | None] = relationship("User")