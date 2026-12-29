"""Shared thread assignments and per-user reading progress."""
from alembic import op
import sqlalchemy as sa

revision = "039"
down_revision = "038"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "inbox_assignments",
        sa.Column("tenant_id", sa.Integer(), primary_key=True),
        sa.Column("thread_id", sa.Integer(), primary_key=True),
        sa.Column("assigned_user_id", sa.Integer(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.CheckConstraint("revision > 0", name="ck_ia_revision"),
        sa.ForeignKeyConstraint(["tenant_id", "thread_id"], ["inbox_threads.tenant_id", "inbox_threads.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "assigned_user_id"], ["users.tenant_id", "users.id"]),
    )
    op.create_index("ix_ia_assigned", "inbox_assignments", ["tenant_id", "assigned_user_id"])
    op.create_table(
        "inbox_reads",
        sa.Column("tenant_id", sa.Integer(), primary_key=True),
        sa.Column("thread_id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), primary_key=True),
        sa.Column("through_id", sa.Integer(), nullable=False),
        sa.CheckConstraint("through_id > 0", name="ck_ir_through"),
        sa.ForeignKeyConstraint(["tenant_id", "thread_id"], ["inbox_threads.tenant_id", "inbox_threads.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"]),
    )
    op.create_index("ix_im_incoming", "inbox_messages", ["tenant_id", "direction", "thread_id", "id"])


def downgrade():
    op.drop_index("ix_im_incoming", table_name="inbox_messages")
    op.drop_table("inbox_reads")
    op.drop_table("inbox_assignments")
