import os
from datetime import UTC, datetime
from sqlalchemy import JSON, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password: Mapped[str] = mapped_column(Text)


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


class DiscordJob(Base):
    __tablename__ = "discord_jobs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    content: Mapped[str] = mapped_column(Text)
    created: Mapped[int] = mapped_column(index=True)
    state: Mapped[str] = mapped_column(String(16), default="pending")
    wish_id: Mapped[str | None] = mapped_column(String(40))
