"""Allow distinct chat sends while keeping each observed transcript position single-use."""
from alembic import op
import sqlalchemy as sa

revision = "042"
down_revision = "041"
branch_labels = depends_on = None


def upgrade():
    op.create_index("ux_wa_private_event", "wa_inbox_events", ["tenant_id", "binding", "id"], unique=True)
    op.create_table("wa_pending_replies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("previous", sa.Integer(), nullable=False),
        sa.Column("outgoing_key", sa.String(36), nullable=False),
        sa.Column("provider_id", sa.String(512)),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "author_id"], ["users.tenant_id", "users.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "binding", "event_id"],
                                ["wa_inbox_events.tenant_id", "wa_inbox_events.binding", "wa_inbox_events.id"]),
        sa.UniqueConstraint("tenant_id", "event_id", "previous", name="uq_pending_position"),
        sa.UniqueConstraint("tenant_id", "outgoing_key", name="uq_pending_key"),
        sa.UniqueConstraint("binding", "provider_id", name="uq_pending_provider"),
        sa.CheckConstraint("state in ('pending','unknown','accepted','sent','delivered','read','failed')",
                           name="ck_pending_state"))
    # NULL preserves legacy reservations and appointment rows without rewriting history.
    op.add_column("wa_inbox_replies", sa.Column("after_message_id", sa.Integer()))
    op.create_index("uq_war_chat_position", "wa_inbox_replies",
                    ["tenant_id", "after_message_id"], unique=True)
    legacy = sa.text("appointment_id IS NULL AND after_message_id IS NULL")
    op.create_index("uq_war_legacy", "wa_inbox_replies", ["tenant_id", "incoming_key"],
                    unique=True, postgresql_where=legacy, sqlite_where=legacy)
    op.create_index("ix_war_origin", "wa_inbox_replies", ["tenant_id", "incoming_key", "id"])
    op.drop_index("uq_war_service", table_name="wa_inbox_replies")


def downgrade():
    if op.get_bind().execute(sa.text(
            "SELECT 1 FROM wa_inbox_replies WHERE after_message_id IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Preserve chat history and reservation keys. Disable sends instead.")
    if op.get_bind().execute(sa.text("SELECT 1 FROM wa_pending_replies LIMIT 1")).first():
        raise RuntimeError("Preserve private replies before downgrading.")
    op.drop_table("wa_pending_replies")
    op.drop_index("ux_wa_private_event", table_name="wa_inbox_events")
    service = sa.text("appointment_id IS NULL")
    op.create_index("uq_war_service", "wa_inbox_replies", ["tenant_id", "incoming_key"],
                    unique=True, postgresql_where=service, sqlite_where=service)
    for name in ("ix_war_origin", "uq_war_legacy", "uq_war_chat_position"):
        op.drop_index(name, table_name="wa_inbox_replies")
    op.drop_column("wa_inbox_replies", "after_message_id")
