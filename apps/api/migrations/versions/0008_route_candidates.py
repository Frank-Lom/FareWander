"""Separate operator route candidates from provider-observed routes."""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.add_column("observed_routes", sa.Column(
        "route_kind", sa.String(length=24), nullable=False,
        server_default="provider_observed"))
    op.create_index("ix_observed_routes_route_kind", "observed_routes", ["route_kind"])


def downgrade():
    op.drop_index("ix_observed_routes_route_kind", table_name="observed_routes")
    op.drop_column("observed_routes", "route_kind")
