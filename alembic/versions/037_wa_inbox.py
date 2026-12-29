"""Receive-only WhatsApp review queue. Existing manual and test messages are untouched."""
from alembic import op
import sqlalchemy as sa

revision = "037"
down_revision = "036"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "wa_inbox_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("provider_id", sa.String(512), nullable=False),
        sa.Column("sender_id", sa.String(256)),
        sa.Column("phone", sa.String(15)),
        sa.Column("body", sa.Text()),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("message_key", sa.String(36)),
        sa.UniqueConstraint("binding", "provider_id", name="uq_wa_inbox_event"),
        sa.UniqueConstraint("tenant_id", "message_key", name="uq_wa_inbox_message"),
        sa.ForeignKeyConstraint(["tenant_id", "message_key"], ["inbox_messages.tenant_id", "inbox_messages.request_key"],
                                name="fk_wa_inbox_message"),
        sa.CheckConstraint("(message_key IS NULL) <> (body IS NULL)", name="ck_wa_inbox_body"),
        sa.CheckConstraint("sender_id IS NOT NULL OR phone IS NOT NULL", name="ck_wa_inbox_sender"),
    )
    op.create_index("ix_wa_inbox_queue", "wa_inbox_events", ["tenant_id", "binding", "message_key", "id"])


def downgrade():
    op.drop_table("wa_inbox_events")
