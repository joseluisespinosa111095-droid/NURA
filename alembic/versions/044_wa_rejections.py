"""Keep only numeric provider rejection codes. Prior attempts remain unattributed."""
from alembic import op
import sqlalchemy as sa

revision = "044"
down_revision = "043"
branch_labels = depends_on = None
TABLES = ("wa_inbox_replies", "wa_pending_replies")


def upgrade():
    for table in TABLES:
        op.add_column(table, sa.Column("meta_error_code", sa.Integer(), nullable=True))


def downgrade():
    for table in reversed(TABLES):
        op.drop_column(table, "meta_error_code")
