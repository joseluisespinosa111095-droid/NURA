"""Optional sales and collection goals in MXN cents by business and local month."""
from alembic import op
import sqlalchemy as sa

revision = "047"
down_revision = "045"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "commercial_goals",
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("month", sa.String(7), nullable=False),
        sa.Column("sold", sa.BigInteger()),
        sa.Column("collected", sa.BigInteger()),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "month"),
        sa.CheckConstraint("sold > 0 AND collected > 0 AND revision > 0"),
    )


def downgrade():
    op.drop_table("commercial_goals")
