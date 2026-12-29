"""Opt-in evidence and a separate one-shot reminder per scheduled interaction."""
from alembic import op
import sqlalchemy as sa

revision = "040"
down_revision = "039"
branch_labels = depends_on = None


def upgrade():
    op.create_index("ux_interactions_tenant_id", "interactions", ["tenant_id", "id"], unique=True)
    op.create_table(
        "wa_appointment_consents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("incoming_key", sa.String(36), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("reference", sa.String(64), nullable=False),
        sa.Column("granted_on", sa.Date(), nullable=False),
        sa.Column("recorded", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "id", name="uq_wac_id"),
        sa.UniqueConstraint("tenant_id", "incoming_key", name="uq_wac_event"),
        sa.ForeignKeyConstraint(["tenant_id", "incoming_key"],
                                ["wa_inbox_events.tenant_id", "wa_inbox_events.message_key"]),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"]),
        sa.CheckConstraint("source in ('form','signed','whatsapp')", name="ck_wac_source"),
    )
    with op.batch_alter_table("wa_inbox_replies") as batch:
        batch.add_column(sa.Column("appointment_id", sa.Integer()))
        batch.add_column(sa.Column("consent_id", sa.Integer()))
        batch.add_column(sa.Column("template_id", sa.String(32)))
        batch.add_column(sa.Column("template_name", sa.String(512)))
        batch.add_column(sa.Column("template_language", sa.String(16)))
        batch.create_foreign_key("fk_war_appointment", "interactions",
                                 ["tenant_id", "appointment_id"], ["tenant_id", "id"])
        batch.create_foreign_key("fk_war_consent", "wa_appointment_consents",
                                 ["tenant_id", "consent_id"], ["tenant_id", "id"])
        batch.create_check_constraint(
            "ck_war_purpose",
            "(appointment_id IS NULL AND consent_id IS NULL AND template_id IS NULL "
            "AND template_name IS NULL AND template_language IS NULL) OR "
            "(appointment_id IS NOT NULL AND consent_id IS NOT NULL AND template_id IS NOT NULL "
            "AND template_name IS NOT NULL AND template_language IS NOT NULL)")
        batch.create_unique_constraint("uq_war_appointment", ["tenant_id", "appointment_id"])
        batch.drop_constraint("uq_war_once", type_="unique")
    op.create_index("uq_war_service", "wa_inbox_replies", ["tenant_id", "incoming_key"], unique=True,
                    postgresql_where=sa.text("appointment_id IS NULL"),
                    sqlite_where=sa.text("appointment_id IS NULL"))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM wa_appointment_consents LIMIT 1")).first():
        raise RuntimeError("Preserve existing consent and delivery records before downgrading.")
    op.drop_index("uq_war_service", table_name="wa_inbox_replies")
    with op.batch_alter_table("wa_inbox_replies") as batch:
        batch.create_unique_constraint("uq_war_once", ["tenant_id", "incoming_key"])
        batch.drop_constraint("uq_war_appointment", type_="unique")
        batch.drop_constraint("ck_war_purpose", type_="check")
        batch.drop_constraint("fk_war_consent", type_="foreignkey")
        batch.drop_constraint("fk_war_appointment", type_="foreignkey")
        for name in ("appointment_id", "consent_id", "template_id", "template_name", "template_language"):
            batch.drop_column(name)
    op.drop_table("wa_appointment_consents")
    op.drop_index("ux_interactions_tenant_id", table_name="interactions")
