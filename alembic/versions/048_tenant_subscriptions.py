"""Commercial subscriptions. No rows or access changes on upgrade."""
from alembic import op
import sqlalchemy as sa

revision = "048"
down_revision = "047"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "tenant_subscriptions",
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("plan", sa.String(16)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("trial_start", sa.Date()),
        sa.Column("trial_end", sa.Date()),
        sa.Column("seat_limit", sa.Integer()),
        sa.Column("intelligence", sa.Boolean()),
        sa.Column("whatsapp", sa.Boolean()),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.CheckConstraint("seat_limit > 0 AND revision > 0"),
        sa.CheckConstraint("trial_start <= trial_end"),
    )


def downgrade():
    # Dropping explicit OFF overrides can restore permissions from the environment.
    if op.get_bind().execute(sa.text("SELECT 1 FROM tenant_subscriptions LIMIT 1")).first():
        raise RuntimeError("Review tenant entitlements before removing subscriptions")
    op.drop_table("tenant_subscriptions")
