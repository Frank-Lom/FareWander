"""Support multiple private Discord destinations per user."""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade():
    op.create_table(
        "discord_webhooks",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("encrypted_url", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("cooldown_minutes", sa.Integer(), server_default="30", nullable=False),
        sa.Column("last_test", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_delivery", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(32), server_default="ready", nullable=False),
        sa.UniqueConstraint("user_id", "name", name="uq_discord_webhook_user_name"),
    )
    op.create_index("ix_discord_webhooks_user_id", "discord_webhooks", ["user_id"])
    with op.batch_alter_table("discord_jobs") as batch:
        batch.add_column(sa.Column("webhook_id", sa.String(64), nullable=True))
        batch.create_foreign_key("fk_discord_jobs_webhook_id_discord_webhooks",
                                 "discord_webhooks", ["webhook_id"], ["id"])
    op.create_index("ix_discord_jobs_webhook_id", "discord_jobs", ["webhook_id"])


def downgrade():
    op.drop_index("ix_discord_jobs_webhook_id", table_name="discord_jobs")
    with op.batch_alter_table("discord_jobs") as batch:
        batch.drop_constraint("fk_discord_jobs_webhook_id_discord_webhooks", type_="foreignkey")
        batch.drop_column("webhook_id")
    op.drop_index("ix_discord_webhooks_user_id", table_name="discord_webhooks")
    op.drop_table("discord_webhooks")
