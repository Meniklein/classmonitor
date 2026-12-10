"""Add attendance journal: lesson marks, student entries and change history."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_attendance_journal"
down_revision = "0002_group_schedule_name"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "attendance_lessons",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("week_parity", sa.String(4), nullable=True),
        sa.Column("lesson_number", sa.Integer(), nullable=False),
        sa.Column("display_number", sa.String(20), nullable=True),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("lesson_time", sa.String(50), nullable=True),
        sa.Column("hours", sa.Integer(), server_default=sa.text("2"), nullable=False),
        sa.Column("schedule_type", sa.String(50), nullable=True),
        sa.Column("schedule_source", sa.String(50), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("marked_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "lesson_number > 0", name="ck_attendance_lesson_number_positive"
        ),
        sa.CheckConstraint("hours > 0", name="ck_attendance_lesson_hours_positive"),
        sa.CheckConstraint("version >= 1", name="ck_attendance_lesson_version_positive"),
        sa.CheckConstraint(
            "week_parity IS NULL OR week_parity IN ('even', 'odd')",
            name="ck_attendance_lesson_week_parity",
        ),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["marked_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "group_id",
            "date",
            "lesson_number",
            name="uq_attendance_lesson_group_date_number",
        ),
    )
    op.create_index(
        "ix_attendance_lessons_group_date", "attendance_lessons", ["group_id", "date"]
    )
    op.create_table(
        "attendance_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("lesson_id", sa.Uuid(), nullable=False),
        sa.Column("student_profile_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "present",
                "excused",
                "unexcused",
                name="attendance_status",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "missed_hours", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("missed_hours >= 0", name="ck_attendance_entry_missed_hours"),
        sa.ForeignKeyConstraint(
            ["lesson_id"], ["attendance_lessons.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["student_profile_id"], ["student_profiles.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "lesson_id",
            "student_profile_id",
            name="uq_attendance_entry_lesson_student",
        ),
    )
    op.create_index(
        "ix_attendance_entries_student", "attendance_entries", ["student_profile_id"]
    )
    op.create_table(
        "attendance_changes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("lesson_id", sa.Uuid(), nullable=False),
        sa.Column("entry_id", sa.Uuid(), nullable=True),
        sa.Column("student_profile_id", sa.Uuid(), nullable=True),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("old_values", postgresql.JSONB(), nullable=True),
        sa.Column("new_values", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["entry_id"], ["attendance_entries.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["lesson_id"], ["attendance_lessons.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["student_profile_id"], ["student_profiles.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_attendance_changes_lesson_created",
        "attendance_changes",
        ["lesson_id", "created_at"],
    )
    op.create_index("ix_attendance_changes_entry", "attendance_changes", ["entry_id"])
    op.create_index(
        "ix_attendance_changes_student", "attendance_changes", ["student_profile_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_attendance_changes_student", table_name="attendance_changes")
    op.drop_index("ix_attendance_changes_entry", table_name="attendance_changes")
    op.drop_index("ix_attendance_changes_lesson_created", table_name="attendance_changes")
    op.drop_table("attendance_changes")
    op.drop_index("ix_attendance_entries_student", table_name="attendance_entries")
    op.drop_table("attendance_entries")
    op.drop_index("ix_attendance_lessons_group_date", table_name="attendance_lessons")
    op.drop_table("attendance_lessons")