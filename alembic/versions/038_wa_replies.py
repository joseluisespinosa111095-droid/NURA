"""Reviewed WhatsApp replies, delivery receipts and persistent opt-outs."""
from alembic import op
import sqlalchemy as sa

revision = "038"
down_revision = "037"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "wa_inbox_replies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("incoming_key", sa.String(36), nullable=False),
        sa.Column("outgoing_key", sa.String(36), nullable=False),
        sa.Column("provider_id", sa.String(512)),
        sa.Column("state", sa.String(16), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "incoming_key"],
                                ["wa_inbox_events.tenant_id", "wa_inbox_events.message_key"]),
        sa.ForeignKeyConstraint(["tenant_id", "outgoing_key"],
                                ["inbox_messages.tenant_id", "inbox_messages.request_key"]),
        sa.UniqueConstraint("tenant_id", "incoming_key", name="uq_war_once"),
        sa.UniqueConstraint("tenant_id", "outgoing_key", name="uq_war_out"),
        sa.UniqueConstraint("binding", "provider_id", name="uq_war_provider"),
        sa.CheckConstraint("state in ('pending','unknown','accepted','sent','delivered','read','failed')",
                           name="ck_war_state"),
    )
    op.create_table(
        "wa_inbox_blocks",
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), primary_key=True),
        sa.Column("binding", sa.String(64), primary_key=True),
        sa.Column("address", sa.String(260), primary_key=True),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
    )
    for field in ("sender_id", "phone"):
        op.create_index("ix_wa_event_" + field, "wa_inbox_events", ["tenant_id", "binding", field, "created"])


def downgrade():
    for field in ("sender_id", "phone"):
        op.drop_index("ix_wa_event_" + field, table_name="wa_inbox_events")
    op.drop_table("wa_inbox_blocks")
    op.drop_table("wa_inbox_replies")
