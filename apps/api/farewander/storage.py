import os
from datetime import UTC, datetime
from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16), default="user", server_default="user")
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    must_change_password: Mapped[bool] = mapped_column(default=False, server_default="false")


class AccountPreference(Base):
    __tablename__ = "account_preferences"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, nullable=False)


class ObservedRoute(Base):
    __tablename__ = "observed_routes"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(64))
    route_kind: Mapped[str] = mapped_column(String(24), index=True, default="provider_observed",
                                            server_default="provider_observed")
    origin: Mapped[str] = mapped_column(String(3), index=True)
    destination: Mapped[str] = mapped_column(String(3), index=True)
    first_seen: Mapped[str] = mapped_column(String(40))
    last_seen: Mapped[str] = mapped_column(String(40), index=True)
    observations: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(default=True, server_default="true")


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    csrf: Mapped[str] = mapped_column(String(64))
    expires: Mapped[int] = mapped_column(Integer, index=True)


class Wish(Base):
    __tablename__ = "wishes"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40), default=lambda: datetime.now(UTC).isoformat())


class UserFareImport(Base):
    __tablename__ = "user_fare_imports"
    __table_args__ = (UniqueConstraint("user_id", "payload_hash", name="uq_user_fare_import_hash"),)
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    trip_identity: Mapped[str] = mapped_column(String(64), index=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)
    imported_at: Mapped[str] = mapped_column(String(40), index=True)


class AlertEvent(Base):
    __tablename__ = "alert_events"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    wish_id: Mapped[str] = mapped_column(ForeignKey("wishes.id"), index=True)
    trip_key: Mapped[str] = mapped_column(String(64), index=True)
    total_cents: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40))


def make_database(url=None):
    url = url or os.getenv("DATABASE_URL", "sqlite:///./farewander.db")
    engine = create_engine(url, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {}, pool_pre_ping=True)
    return engine, sessionmaker(engine, expire_on_commit=False)


class FareObservation(Base):
    __tablename__ = "fare_observations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str] = mapped_column(String(64), index=True)
    source: Mapped[str] = mapped_column(String(64))
    demo: Mapped[bool]
    label: Mapped[str] = mapped_column(String(120))
    fare_mode: Mapped[str] = mapped_column(String(16))
    party: Mapped[int]
    current_cents: Mapped[int | None]
    available: Mapped[bool]
    first_seen: Mapped[str] = mapped_column(String(40))
    last_seen: Mapped[str] = mapped_column(String(40))
    checked_at: Mapped[str] = mapped_column(String(40), index=True)


class FareChange(Base):
    __tablename__ = "fare_changes"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str] = mapped_column(String(64), index=True)
    observation_id: Mapped[str] = mapped_column(String(64))
    changed_at: Mapped[str] = mapped_column(String(40), index=True)
    label: Mapped[str] = mapped_column(String(120))
    source: Mapped[str] = mapped_column(String(64))
    demo: Mapped[bool]
    old_cents: Mapped[int | None]
    new_cents: Mapped[int | None]
    available: Mapped[bool]


class DiscordChannel(Base):
    __tablename__ = "discord_channels"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    encrypted_url: Mapped[str] = mapped_column(Text)
    cooldown_minutes: Mapped[int]
    last_test: Mapped[int] = mapped_column(default=0)
    last_delivery: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(32), default="ready")


class DiscordWebhook(Base):
    __tablename__ = "discord_webhooks"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_discord_webhook_user_name"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    encrypted_url: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(default=True, server_default="true")
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    last_test: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_delivery: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_validation: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(32), default="ready", server_default="ready")


class DiscordJob(Base):
    __tablename__ = "discord_jobs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    content: Mapped[str] = mapped_column(Text)
    created: Mapped[int] = mapped_column(index=True)
    state: Mapped[str] = mapped_column(String(16), default="pending")
    wish_id: Mapped[str | None] = mapped_column(String(40))
    webhook_id: Mapped[str | None] = mapped_column(ForeignKey("discord_webhooks.id"), index=True)
    updated_at: Mapped[str | None] = mapped_column(String(40))
    completed_at: Mapped[str | None] = mapped_column(String(40))
    failure_code: Mapped[str | None] = mapped_column(String(64))
    failure_diagnostic: Mapped[dict | None] = mapped_column(JSON)


class RuntimeSetting(Base):
    __tablename__ = "runtime_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[str] = mapped_column(String(40))


class ProviderConfig(Base):
    __tablename__ = "provider_configs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    kind: Mapped[str] = mapped_column(String(32))
    capabilities: Mapped[list] = mapped_column(JSON)
    limits: Mapped[dict] = mapped_column(JSON)
    options: Mapped[dict] = mapped_column(JSON)
    credential_ciphertext: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(default=False)
    approved_by: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[str] = mapped_column(String(40))


class AdminAudit(Base):
    __tablename__ = "admin_audit"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(64), index=True)
    target: Mapped[str] = mapped_column(String(120))
    detail: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40), index=True)


class ScanRun(Base):
    __tablename__ = "scan_runs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    origin: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), index=True)
    requested_at: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[str | None] = mapped_column(String(40))
    finished_at: Mapped[str | None] = mapped_column(String(40))
    scanned: Mapped[int] = mapped_column(Integer, default=0)
    queued: Mapped[int] = mapped_column(Integer, default=0)
    sent: Mapped[int] = mapped_column(Integer, default=0)
    error_type: Mapped[str | None] = mapped_column(String(80))


class ScanTask(Base):
    """Deduplicated route/date inventory work selected within provider limits."""
    __tablename__ = "scan_tasks"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(3), index=True)
    destination: Mapped[str] = mapped_column(String(3), index=True)
    travel_date: Mapped[str] = mapped_column(String(10), index=True)
    party: Mapped[int] = mapped_column(Integer)
    priority_tier: Mapped[str] = mapped_column(String(16), default="general", server_default="general")
    state: Mapped[str] = mapped_column(String(32), index=True)
    last_checked_at: Mapped[str | None] = mapped_column(String(40))
    updated_at: Mapped[str] = mapped_column(String(40), index=True)
    last_failure_code: Mapped[str | None] = mapped_column(String(64))
    provider_diagnostic: Mapped[dict | None] = mapped_column(JSON)


class WorkerState(Base):
    __tablename__ = "worker_state"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    started_at: Mapped[str] = mapped_column(String(40))
    heartbeat_at: Mapped[str] = mapped_column(String(40))
    last_success_at: Mapped[str | None] = mapped_column(String(40))
    next_scan_at: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16))


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    email_address: Mapped[str | None] = mapped_column(String(254))
    email_enabled: Mapped[bool] = mapped_column(default=False)
    push_enabled: Mapped[bool] = mapped_column(default=False)
    timezone: Mapped[str] = mapped_column(String(64), default="America/Chicago")
    quiet_start: Mapped[int] = mapped_column(Integer, default=22)
    quiet_end: Mapped[int] = mapped_column(Integer, default=8)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=30)
    last_email_delivery: Mapped[int] = mapped_column(Integer, default=0)
    last_push_delivery: Mapped[int] = mapped_column(Integer, default=0)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    ciphertext: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40))


class DeliveryJob(Base):
    __tablename__ = "delivery_jobs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    wish_id: Mapped[str | None] = mapped_column(String(40))
    channel: Mapped[str] = mapped_column(String(16))
    event_key: Mapped[str] = mapped_column(String(64))
    subject: Mapped[str] = mapped_column(String(160))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    failure_code: Mapped[str | None] = mapped_column(String(64))
