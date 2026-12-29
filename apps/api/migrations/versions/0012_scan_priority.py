"""Persist scanner priority tiers for fair, booking-aware queue ordering."""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade():
    with op.batch_alter_table("scan_tasks") as batch:
        batch.add_column(sa.Column("priority_tier", sa.String(length=16),
                                   nullable=False, server_default="general"))


def downgrade():
    with op.batch_alter_table("scan_tasks") as batch:
        batch.drop_column("priority_tier")
