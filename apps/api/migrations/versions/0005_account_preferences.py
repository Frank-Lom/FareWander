"""Add private account-level airport preferences."""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.create_table(
        "account_preferences",
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("account_preferences")
