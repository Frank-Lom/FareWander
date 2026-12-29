"""Keep bounded Discord delivery outcomes and timestamps."""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade():
    with op.batch_alter_table("discord_jobs") as batch:
        batch.add_column(sa.Column("updated_at", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("completed_at", sa.String(length=40), nullable=True))
        batch.add_column(sa.Column("failure_code", sa.String(length=64), nullable=True))


def downgrade():
    with op.batch_alter_table("discord_jobs") as batch:
        batch.drop_column("failure_code")
        batch.drop_column("completed_at")
        batch.drop_column("updated_at")
