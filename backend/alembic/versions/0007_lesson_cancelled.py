"""Add cancelled flag and reason to attendance lessons."""

import sqlalchemy as sa
from alembic import op

revision = "0007_lesson_cancelled"
down_revision = "0006_grade_scale_1_to_5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "attendance_lessons",
        sa.Column(
            "is_cancelled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "attendance_lessons",
        sa.Column("cancel_reason", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("attendance_lessons", "cancel_reason")
    op.drop_column("attendance_lessons", "is_cancelled")
