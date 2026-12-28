"""Opt-in business hours and tenant-bound appointment assignments."""
from alembic import op
import sqlalchemy as sa

revision = "036"
down_revision = "035"
branch_labels = depends_on = None


def upgrade():
    op.create_table("calendar_settings",
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("week", sa.JSON(), nullable=False),
        sa.Column("provider_ids", sa.JSON(), nullable=False))
    # The person who logged a past visit is not necessarily the person who saw the client.
    with op.batch_alter_table("interactions") as batch:
        batch.add_column(sa.Column("assigned_user_id", sa.Integer()))
        batch.add_column(sa.Column("duration_minutes", sa.Integer()))
        batch.add_column(sa.Column("service_name", sa.String(80)))
        batch.add_column(sa.Column("original_booking", sa.JSON()))
        batch.create_foreign_key("fk_calendar_provider", "users", ["tenant_id", "assigned_user_id"],
                                 ["tenant_id", "id"], ondelete="RESTRICT")
        batch.create_check_constraint("ck_calendar_duration",
            "(assigned_user_id IS NULL AND duration_minutes IS NULL) OR "
            "(assigned_user_id IS NOT NULL AND duration_minutes IS NOT NULL AND "
            "duration_minutes IN (15,30,45,60,75,90,105,120))")
        batch.create_index("ix_calendar_pending", ["tenant_id", "next_follow_up_at"])


def downgrade():
    with op.batch_alter_table("interactions") as batch:
        batch.drop_index("ix_calendar_pending")
        batch.drop_constraint("ck_calendar_duration", type_="check")
        batch.drop_constraint("fk_calendar_provider", type_="foreignkey")
        for name in ("original_booking", "service_name", "duration_minutes", "assigned_user_id"):
            batch.drop_column(name)
    op.drop_table("calendar_settings")
