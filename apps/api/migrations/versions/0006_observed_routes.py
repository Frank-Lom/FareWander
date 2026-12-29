"""Track provider-returned routes for bounded anywhere searches."""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.create_table(
        "observed_routes",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("origin", sa.String(length=3), nullable=False),
        sa.Column("destination", sa.String(length=3), nullable=False),
        sa.Column("first_seen", sa.String(length=40), nullable=False),
        sa.Column("last_seen", sa.String(length=40), nullable=False),
        sa.Column("observations", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_observed_routes_origin", "observed_routes", ["origin"])
    op.create_index("ix_observed_routes_destination", "observed_routes", ["destination"])
    op.create_index("ix_observed_routes_last_seen", "observed_routes", ["last_seen"])


def downgrade():
    op.drop_index("ix_observed_routes_last_seen", table_name="observed_routes")
    op.drop_index("ix_observed_routes_destination", table_name="observed_routes")
    op.drop_index("ix_observed_routes_origin", table_name="observed_routes")
    op.drop_table("observed_routes")
