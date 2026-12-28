"""Initial accounts, sessions, wishes and demo alert outbox."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None


def upgrade():
    op.create_table("users", sa.Column("id", sa.String(40), primary_key=True),
                    sa.Column("username", sa.String(64), nullable=False, unique=True),
                    sa.Column("password", sa.Text(), nullable=False))
    op.create_table("sessions", sa.Column("id", sa.String(64), primary_key=True),
                    sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("csrf", sa.String(64), nullable=False), sa.Column("expires", sa.Integer(), nullable=False))
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_index("ix_sessions_expires", "sessions", ["expires"])
    op.create_table("wishes", sa.Column("id", sa.String(40), primary_key=True),
                    sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("payload", sa.JSON(), nullable=False), sa.Column("created_at", sa.String(40), nullable=False))
    op.create_index("ix_wishes_user_id", "wishes", ["user_id"])
    op.create_table("alert_events", sa.Column("id", sa.String(64), primary_key=True),
                    sa.Column("wish_id", sa.String(40), sa.ForeignKey("wishes.id"), nullable=False),
                    sa.Column("trip_key", sa.String(64), nullable=False), sa.Column("total_cents", sa.Integer(), nullable=False),
                    sa.Column("payload", sa.JSON(), nullable=False), sa.Column("created_at", sa.String(40), nullable=False))
    op.create_index("ix_alert_events_wish_id", "alert_events", ["wish_id"])
    op.create_index("ix_alert_events_trip_key", "alert_events", ["trip_key"])


def downgrade():
    for table in ["alert_events", "wishes", "sessions", "users"]:
        op.drop_table(table)
