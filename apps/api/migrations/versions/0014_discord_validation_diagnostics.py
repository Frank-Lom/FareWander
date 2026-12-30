"""Persist safe Discord delivery diagnostics and validation cooldown."""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"


def upgrade():
    with op.batch_alter_table("discord_webhooks") as batch:
        batch.add_column(sa.Column("last_validation", sa.Integer(), server_default="0", nullable=False))
    with op.batch_alter_table("discord_jobs") as batch:
        batch.add_column(sa.Column("failure_diagnostic", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("discord_jobs") as batch:
        batch.drop_column("failure_diagnostic")
    with op.batch_alter_table("discord_webhooks") as batch:
        batch.drop_column("last_validation")
