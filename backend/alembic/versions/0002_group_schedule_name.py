"""Add schedule_name to groups for binding to the external schedule."""

import sqlalchemy as sa
from alembic import op

revision = "0002_group_schedule_name"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("groups", sa.Column("schedule_name", sa.String(100), nullable=True))
    op.create_unique_constraint("uq_groups_schedule_name", "groups", ["schedule_name"])


def downgrade() -> None:
    op.drop_constraint("uq_groups_schedule_name", "groups", type_="unique")
    op.drop_column("groups", "schedule_name")