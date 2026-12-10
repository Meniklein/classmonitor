"""Convert grades from the 0-10 scale to integer grades from 1 to 5."""

from alembic import op

revision = "0006_grade_scale_1_to_5"
down_revision = "0005_classmonitor_invites"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("grades") as batch_op:
        batch_op.drop_constraint("ck_grade_value_scale", type_="check")
    op.execute(
        """
        UPDATE grades
        SET value = CASE
            WHEN value <= 2 THEN 1
            WHEN value <= 4 THEN 2
            WHEN value <= 6 THEN 3
            WHEN value <= 8 THEN 4
            ELSE 5
        END
        """
    )
    with op.batch_alter_table("grades") as batch_op:
        batch_op.create_check_constraint(
            "ck_grade_value_scale",
            "value >= 1 AND value <= 5 AND value = CAST(value AS INTEGER)",
        )


def downgrade() -> None:
    # The original 0-10 values cannot be restored after conversion; the
    # downgrade only widens the constraint again.
    with op.batch_alter_table("grades") as batch_op:
        batch_op.drop_constraint("ck_grade_value_scale", type_="check")
    with op.batch_alter_table("grades") as batch_op:
        batch_op.create_check_constraint(
            "ck_grade_value_scale", "value >= 0 AND value <= 10"
        )
