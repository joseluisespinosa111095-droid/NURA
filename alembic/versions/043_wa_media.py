"""Private pilot media. No public paths or durable provider URLs."""
from alembic import op
import sqlalchemy as sa

revision = "043"
down_revision = "042"
branch_labels = depends_on = None


def upgrade():
    op.create_table("wa_inbox_media",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("event_id", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(36), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("filename", sa.String(160), nullable=False),
        sa.Column("mime", sa.String(120), nullable=False),
        sa.Column("remote_id", sa.String(32)),
        sa.Column("digest", sa.String(64)),
        sa.Column("content", sa.LargeBinary()),
        sa.ForeignKeyConstraint(["tenant_id", "binding", "event_id"],
            ["wa_inbox_events.tenant_id", "wa_inbox_events.binding", "wa_inbox_events.id"]),
        sa.UniqueConstraint("tenant_id", "binding", "origin", name="uq_media_origin"),
        sa.CheckConstraint("content IS NOT NULL OR remote_id IS NOT NULL", name="ck_media_source"))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM wa_inbox_media LIMIT 1")).first():
        raise RuntimeError("Preserve pilot attachments before downgrading.")
    op.drop_table("wa_inbox_media")
