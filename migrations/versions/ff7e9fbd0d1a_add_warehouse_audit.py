"""Record manual warehouse changes and mobile operation times."""

import sqlalchemy as sa
from alembic import op

revision = "ff7e9fbd0d1a"
down_revision = "eb4a2b36f977"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("warehouse_operations", sa.Column("occurred_at", sa.DateTime(timezone=True)))
    op.create_table(
        "warehouse_audit_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("product_name", sa.String()),
        sa.Column("product_code", sa.String()),
        sa.Column("shelf_code", sa.String()),
        sa.Column("before_quantity", sa.Integer()),
        sa.Column("after_quantity", sa.Integer()),
        sa.Column("reason", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_warehouse_audit_events_created_at", "warehouse_audit_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_warehouse_audit_events_created_at", table_name="warehouse_audit_events")
    op.drop_table("warehouse_audit_events")
    op.drop_column("warehouse_operations", "occurred_at")
