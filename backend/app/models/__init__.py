"""Модели данных первой веб-версии."""

from .attendance import AttendanceChange, AttendanceEntry, AttendanceLesson, AttendanceStatus
from .audit import AuditLog
from .base import Base
from .grades import Grade, GradeChange
from .org import Department, Group, GroupMembership, StudentProfile
from .users import (
    CuratorAssignment,
    DepartmentHeadAssignment,
    Invite,
    InviteRole,
    StarostaAssignment,
    User,
    UserRole,
)

__all__ = [
    "AttendanceChange",
    "AttendanceEntry",
    "AttendanceLesson",
    "AttendanceStatus",
    "AuditLog",
    "Base",
    "CuratorAssignment",
    "Department",
    "DepartmentHeadAssignment",
    "Grade",
    "GradeChange",
    "Group",
    "GroupMembership",
    "Invite",
    "InviteRole",
    "StarostaAssignment",
    "StudentProfile",
    "User",
    "UserRole",
]