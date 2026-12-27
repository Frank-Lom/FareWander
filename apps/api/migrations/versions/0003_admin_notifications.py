"""Admin operations, provider configuration and notification channels."""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.add_column("users", sa.Column("role", sa.String(16), nullable=False, server_default="user"))
    op.add_column("users", sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table("runtime_settings",
                    sa.Column("key", sa.String(64), primary_key=True),
                    sa.Column("value", sa.JSON(), nullable=False),
                    sa.Column("updated_at", sa.String(40), nullable=False))
    op.create_table("provider_configs",
                    sa.Column("id", sa.String(40), primary_key=True),
                    sa.Column("name", sa.String(80), nullable=False, unique=True),
                    sa.Column("kind", sa.String(32), nullable=False),
                    sa.Column("capabilities", sa.JSON(), nullable=False),
                    sa.Column("limits", sa.JSON(), nullable=False),
                    sa.Column("options", sa.JSON(), nullable=False),
                    sa.Column("credential_ciphertext", sa.Text()),
                    sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
                    sa.Column("approved_by", sa.String(120)),
                    sa.Column("updated_at", sa.String(40), nullable=False))
    op.create_table("admin_audit",
                    sa.Column("id", sa.String(40), primary_key=True),
                    sa.Column("actor", sa.String(80), nullable=False),
                    sa.Column("action", sa.String(64), nullable=False),
                    sa.Column("target", sa.String(120), nullable=False),
                    sa.Column("detail", sa.JSON(), nullable=False),
                    sa.Column("created_at", sa.String(40), nullable=False))
    op.create_index("ix_admin_audit_action", "admin_audit", ["action"])
    op.create_index("ix_admin_audit_created_at", "admin_audit", ["created_at"])
    op.create_table("scan_runs",
                    sa.Column("id", sa.String(40), primary_key=True),
                    sa.Column("origin", sa.String(16), nullable=False),
                    sa.Column("status", sa.String(16), nullable=False),
                    sa.Column("requested_at", sa.String(40), nullable=False),
                    sa.Column("started_at", sa.String(40)),
                    sa.Column("finished_at", sa.String(40)),
                    sa.Column("scanned", sa.Integer(), nullable=False, server_default="0"),
                    sa.Column("queued", sa.Integer(), nullable=False, server_default="0"),
                    sa.Column("sent", sa.Integer(), nullable=False, server_default="0"),
                    sa.Column("error_type", sa.String(80)))
    op.create_index("ix_scan_runs_status", "scan_runs", ["status"])
    op.create_table("worker_state",
                    sa.Column("id", sa.String(32), primary_key=True),
                    sa.Column("started_at", sa.String(40), nullable=False),
                    sa.Column("heartbeat_at", sa.String(40), nullable=False),
                    sa.Column("last_success_at", sa.String(40)),
                    sa.Column("status", sa.String(16), nullable=False))
    op.create_table("notification_preferences",
                    sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), primary_key=True),
                    sa.Column("email_address", sa.String(254)),
                    sa.Column("email_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
                    sa.Column("push_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
                    sa.Column("timezone", sa.String(64), nullable=False, server_default="America/Chicago"),
                    sa.Column("quiet_start", sa.Integer(), nullable=False, server_default="22"),
                    sa.Column("quiet_end", sa.Integer(), nullable=False, server_default="8"),
                    sa.Column("cooldown_minutes", sa.Integer(), nullable=False, server_default="30"),
                    sa.Column("last_email_delivery", sa.Integer(), nullable=False, server_default="0"),
                    sa.Column("last_push_delivery", sa.Integer(), nullable=False, server_default="0"))
    op.create_table("push_subscriptions",
                    sa.Column("id", sa.String(64), primary_key=True),
                    sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("ciphertext", sa.Text(), nullable=False),
                    sa.Column("created_at", sa.String(40), nullable=False))
    op.create_index("ix_push_subscriptions_user_id", "push_subscriptions", ["user_id"])
    op.create_table("delivery_jobs",
                    sa.Column("id", sa.String(64), primary_key=True),
                    sa.Column("user_id", sa.String(40), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("wish_id", sa.String(40)),
                    sa.Column("channel", sa.String(16), nullable=False),
                    sa.Column("event_key", sa.String(64), nullable=False),
                    sa.Column("subject", sa.String(160), nullable=False),
                    sa.Column("content", sa.Text(), nullable=False),
                    sa.Column("created_at", sa.String(40), nullable=False),
                    sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
                    sa.Column("failure_code", sa.String(64)))
    op.create_index("ix_delivery_jobs_user_id", "delivery_jobs", ["user_id"])
    op.create_index("ix_delivery_jobs_created_at", "delivery_jobs", ["created_at"])
    op.create_index("ix_delivery_jobs_status", "delivery_jobs", ["status"])


def downgrade():
    for table in ("delivery_jobs", "push_subscriptions", "notification_preferences", "worker_state",
                  "scan_runs", "admin_audit", "provider_configs", "runtime_settings"):
        op.drop_table(table)
    op.drop_column("users", "active")
    op.drop_column("users", "role")
