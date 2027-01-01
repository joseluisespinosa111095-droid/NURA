"""Personal pins and scoped WhatsApp action metadata."""
from alembic import op
import sqlalchemy as sa

revision = "046"
down_revision = "045"
branch_labels = depends_on = None


def reply_fk(key="outgoing_key"):
    return sa.ForeignKeyConstraint(["tenant_id", key],
        ["wa_inbox_replies.tenant_id", "wa_inbox_replies.outgoing_key"],
        ondelete="CASCADE" if key == "outgoing_key" else None)


def upgrade():
    op.create_table("inbox_pins",
        sa.Column("tenant_id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), primary_key=True),
        sa.Column("thread_id", sa.Integer(), primary_key=True),
        sa.ForeignKeyConstraint(["tenant_id", "thread_id"], ["inbox_threads.tenant_id", "inbox_threads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"))
    op.create_table("wa_chat_actions",
        sa.Column("tenant_id", sa.Integer(), primary_key=True),
        sa.Column("outgoing_key", sa.String(36), primary_key=True),
        sa.Column("target_key", sa.String(36)),
        sa.Column("reaction", sa.Boolean(), nullable=False),
        sa.Column("retry_key", sa.String(36)),
        reply_fk(), reply_fk("retry_key"),
        sa.ForeignKeyConstraint(["tenant_id", "target_key"], ["inbox_messages.tenant_id", "inbox_messages.request_key"]),
        sa.UniqueConstraint("tenant_id", "retry_key", name="uq_wa_manual_retry"))
    op.create_table("wa_peer_reactions",
        sa.Column("tenant_id", sa.Integer(), primary_key=True),
        sa.Column("outgoing_key", sa.String(36), primary_key=True),
        sa.Column("emoji", sa.String(32), nullable=False),
        sa.Column("observed", sa.DateTime(timezone=True), nullable=False),
        reply_fk())


def downgrade():
    for table in ("wa_peer_reactions", "wa_chat_actions", "inbox_pins"):
        op.drop_table(table)
