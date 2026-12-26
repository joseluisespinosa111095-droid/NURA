"""Optional catalog identity, stock snapshots and sandbox connector."""
import sqlalchemy as sa
from alembic import op

revision = "035"
down_revision = "034"
branch_labels = depends_on = None

fields = dict(sku=80, barcode=80, brand=100, category=100, attributes=500, external_id=120)


def upgrade():
    for field, size in fields.items():
        op.add_column("commerce_items", sa.Column(field, sa.String(size)))
    op.add_column("commerce_items", sa.Column("stock_snapshot", sa.JSON()))
    op.add_column("commerce_items", sa.Column("origin", sa.String(20), nullable=False, server_default="manual"))
    for field in ("sku", "barcode", "external_id"):
        op.create_index("uq_catalog_" + field, "commerce_items", ["tenant_id", field], unique=True)
    op.create_table("catalog_connections",
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), primary_key=True),
        sa.Column("mode", sa.String(20), nullable=False))


def downgrade():
    op.drop_table("catalog_connections")
    for field in ("sku", "barcode", "external_id"):
        op.drop_index("uq_catalog_" + field, table_name="commerce_items")
    for field in [*fields, "stock_snapshot", "origin"]:
        op.drop_column("commerce_items", field)
