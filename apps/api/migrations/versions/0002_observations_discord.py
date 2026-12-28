"""Add bounded fare history and encrypted Discord delivery."""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def string(name, length, *, primary=False):
    return sa.Column(name, sa.String(length), nullable=False, primary_key=primary)


def upgrade():
    op.create_table("fare_observations",
                    string("id", 64, primary=True), string("scope", 64), string("source", 64),
                    sa.Column("demo", sa.Boolean(), nullable=False), string("label", 120),
                    string("fare_mode", 16), sa.Column("party", sa.Integer(), nullable=False),
                    sa.Column("current_cents", sa.Integer()),
                    sa.Column("available", sa.Boolean(), nullable=False),
                    string("first_seen", 40), string("last_seen", 40), string("checked_at", 40))
    op.create_table("fare_changes",
                    string("id", 64, primary=True), string("scope", 64), string("observation_id", 64),
                    string("changed_at", 40), string("label", 120), string("source", 64),
                    sa.Column("demo", sa.Boolean(), nullable=False),
                    sa.Column("old_cents", sa.Integer()), sa.Column("new_cents", sa.Integer()),
                    sa.Column("available", sa.Boolean(), nullable=False))
    op.create_table("discord_channels",
                    sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), primary_key=True),
                    sa.Column("encrypted_url", sa.Text(), nullable=False),
                    sa.Column("cooldown_minutes", sa.Integer(), nullable=False),
                    sa.Column("last_test", sa.Integer(), nullable=False),
                    sa.Column("last_delivery", sa.Integer(), nullable=False), string("status", 32))
    op.create_table("discord_jobs",
                    string("id", 64, primary=True),
                    sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("content", sa.Text(), nullable=False),
                    sa.Column("created", sa.Integer(), nullable=False), string("state", 16),
                    sa.Column("wish_id", sa.String(40)))
    for table, columns in {
        "fare_observations": ("scope", "checked_at"),
        "fare_changes": ("scope", "changed_at"),
        "discord_jobs": ("user_id", "created"),
    }.items():
        for column in columns:
            op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade():
    for table in ("discord_jobs", "discord_channels", "fare_changes", "fare_observations"):
        op.drop_table(table)
