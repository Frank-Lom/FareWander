"""Track bounded, deduplicated provider route/date tasks and next scan time."""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.create_table(
        "scan_tasks",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("origin", sa.String(length=3), nullable=False),
        sa.Column("destination", sa.String(length=3), nullable=False),
        sa.Column("travel_date", sa.String(length=10), nullable=False),
        sa.Column("party", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("last_checked_at", sa.String(length=40)),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
    )
    op.create_index("ix_scan_tasks_origin", "scan_tasks", ["origin"])
    op.create_index("ix_scan_tasks_destination", "scan_tasks", ["destination"])
    op.create_index("ix_scan_tasks_travel_date", "scan_tasks", ["travel_date"])
    op.create_index("ix_scan_tasks_state", "scan_tasks", ["state"])
    op.create_index("ix_scan_tasks_updated_at", "scan_tasks", ["updated_at"])
    op.add_column("worker_state", sa.Column("next_scan_at", sa.String(length=40)))


def downgrade():
    op.drop_column("worker_state", "next_scan_at")
    op.drop_index("ix_scan_tasks_updated_at", table_name="scan_tasks")
    op.drop_index("ix_scan_tasks_state", table_name="scan_tasks")
    op.drop_index("ix_scan_tasks_travel_date", table_name="scan_tasks")
    op.drop_index("ix_scan_tasks_destination", table_name="scan_tasks")
    op.drop_index("ix_scan_tasks_origin", table_name="scan_tasks")
    op.drop_table("scan_tasks")
