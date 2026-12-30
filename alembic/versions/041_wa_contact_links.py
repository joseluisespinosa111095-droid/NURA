"""Explicit, revocable sender links. Historic reviews are never backfilled."""
from alembic import op
import sqlalchemy as sa

revision = "041"
down_revision = "040"
branch_labels = depends_on = None


def upgrade():
    op.add_column("wa_inbox_events", sa.Column("auto_linked", sa.Boolean(), nullable=False,
                                               server_default=sa.false()))
    op.create_table(
        "wa_contact_links",
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("phone", sa.String(15), nullable=False),
        sa.Column("sender_id", sa.String(256)),
        sa.Column("thread_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("source_key", sa.String(36), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "binding", "phone"),
        sa.UniqueConstraint("tenant_id", "binding", "sender_id", name="uq_wcl_sender"),
        sa.UniqueConstraint("tenant_id", "thread_id", name="uq_wcl_thread"),
        sa.ForeignKeyConstraint(["tenant_id", "thread_id"], ["inbox_threads.tenant_id", "inbox_threads.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "source_key"], ["wa_inbox_events.tenant_id", "wa_inbox_events.message_key"]),
    )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM wa_contact_links LIMIT 1")).first():
        raise RuntimeError("Remove remembered WhatsApp links before downgrading.")
    op.drop_table("wa_contact_links")
    op.drop_column("wa_inbox_events", "auto_linked")
