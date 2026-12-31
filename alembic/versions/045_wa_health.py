"""Persist bounded, per-binding pilot diagnostics without message or credential data."""
from alembic import op
import sqlalchemy as sa

revision = "045"
down_revision = "044"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "wa_health_checks",
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("slot", sa.Integer(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("code", sa.Integer()),
        sa.Column("issues", sa.JSON(), nullable=False),
        sa.Column("permissions", sa.String(24), nullable=False),
        sa.Column("access", sa.String(24), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "binding", "slot"),
    )


def downgrade():
    op.drop_table("wa_health_checks")
