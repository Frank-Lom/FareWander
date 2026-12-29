"""Keep provider failure state and sanitized diagnostics with scan tasks."""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade():
    with op.batch_alter_table("scan_tasks") as batch:
        batch.alter_column("state", existing_type=sa.String(length=16),
                           type_=sa.String(length=32), existing_nullable=False)
        batch.add_column(sa.Column("last_failure_code", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("provider_diagnostic", sa.JSON(), nullable=True))


def downgrade():
    op.execute("UPDATE scan_tasks SET state = 'unavailable' WHERE state = 'provider_unavailable'")
    with op.batch_alter_table("scan_tasks") as batch:
        batch.drop_column("provider_diagnostic")
        batch.drop_column("last_failure_code")
        batch.alter_column("state", existing_type=sa.String(length=32),
                           type_=sa.String(length=16), existing_nullable=False)
