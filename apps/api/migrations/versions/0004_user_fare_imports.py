"""Add private, user-submitted fare observations."""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.create_table(
        "user_fare_imports",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("trip_identity", sa.String(64), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("imported_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("user_id", "payload_hash", name="uq_user_fare_import_hash"),
    )
    for column in ("user_id", "trip_identity", "imported_at"):
        op.create_index(f"ix_user_fare_imports_{column}", "user_fare_imports", [column])


def downgrade():
    op.drop_table("user_fare_imports")
