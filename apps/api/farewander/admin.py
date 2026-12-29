"""Validated administrative configuration helpers. No provider is activated here."""
import os
import re
from pathlib import Path

from cryptography.fernet import Fernet
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator

PROVIDER_CAPABILITIES = {
    "frontier_gowild": {"pass"},
    "frontier_paid": {"paid"},
    "duffel_travelport": {"paid"},
    "oag_schedules": {"schedule"},
    "flightaware_status": {"schedule", "status"},
}


def secret_cipher(name="PROVIDER_ENCRYPTION_KEY_FILE"):
    try:
        path = os.getenv(name)
        key = Path(path).read_bytes().strip() if path else os.getenv(name.removesuffix("_FILE"), "").encode()
        return Fernet(key) if key else None
    except (OSError, ValueError):
        return None


class ProviderInput(BaseModel):
    name: str = Field(min_length=2, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")
    kind: str
    capabilities: list[str] = Field(min_length=1, max_length=3)
    requests_per_minute: int = Field(ge=1, le=1000)
    ttl_seconds: int = Field(ge=30, le=86400)
    credential: SecretStr | None = None
    options: dict = Field(default_factory=dict, max_length=20)
    enabled: bool = False
    authorization_reference: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def capability_scope(self):
        expected = PROVIDER_CAPABILITIES.get(self.kind)
        if not expected or set(self.capabilities) != expected:
            raise ValueError("Provider kind and declared capabilities must match the supported scope")
        if self.enabled and not self.authorization_reference:
            raise ValueError("An authorization reference is required before activation")
        if len(str(self.options).encode()) > 4096:
            raise ValueError("Provider options are too large")
        if _contains_secret_key(self.options):
            raise ValueError("Put credentials in the encrypted credential field, not provider options")
        return self


class UserUpdate(BaseModel):
    active: bool | None = None
    role: str | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.active is None and self.role is None:
            raise ValueError("Specify account status or role")
        if self.role is not None and self.role not in {"user", "admin"}:
            raise ValueError("Role must be user or admin")
        return self


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=12, max_length=128)


class ApplicationSettings(BaseModel):
    registration_enabled: bool = True
    max_party_size: int = Field(default=9, ge=1, le=9)
    max_origins: int = Field(default=8, ge=1, le=8)
    max_destinations: int = Field(default=12, ge=1, le=12)
    max_search_days: int = Field(default=180, ge=1, le=365)
    notification_limit_per_hour: int = Field(default=20, ge=1, le=120)
    provider_enabled: bool = True
    provider_requests_per_minute: int = Field(default=12, ge=1, le=60)
    provider_max_concurrency: int = Field(default=1, ge=1, le=1)
    provider_cache_ttl_seconds: int = Field(default=1800, ge=300, le=21600)
    provider_failure_cooldown_seconds: int = Field(default=300, ge=30, le=86400)
    observation_retention_days: int = Field(default=30, ge=1, le=90)


class ScheduleUpdate(BaseModel):
    interval_seconds: int = Field(ge=300, le=86400)
    max_wishes_per_run: int = Field(ge=1, le=30)
    history_days: int = Field(ge=1, le=90)
    audit_days: int = Field(default=90, ge=1, le=365)
    discovery_enabled: bool = False
    discovery_catalog_auto_update: bool = False
    discovery_budget_per_run: int = Field(default=0, ge=0, le=6)
    discovery_request_units_per_run: int = Field(default=12, ge=0, le=120)
    discovery_daily_budget: int = Field(default=12, ge=0, le=120)
    discovery_requests_per_minute: int = Field(default=2, ge=0, le=12)
    discovery_interactive_reserve_per_minute: int = Field(default=6, ge=1, le=60)
    discovery_origins: list[str] = Field(default_factory=list, max_length=8)
    discovery_catalog_refresh_days: int = Field(default=30, ge=14, le=90)
    discovery_party: int = Field(default=2, ge=1, le=9)
    discovery_early_booking_days: int = Field(default=30, ge=0, le=180)
    discovery_early_every_runs: int = Field(default=4, ge=1, le=30)
    discovery_max_stops: int = Field(default=1, ge=0, le=2)
    discovery_return_nights: list[int] = Field(default_factory=lambda: [1, 2], min_length=1, max_length=3)

    @field_validator("discovery_return_nights")
    @classmethod
    def valid_return_nights(cls, values):
        normalized = sorted(set(values))
        if any(value < 1 or value > 14 for value in normalized):
            raise ValueError("Return stay nights must be between 1 and 14")
        return normalized

    @field_validator("discovery_origins")
    @classmethod
    def valid_discovery_origins(cls, values):
        normalized = list(dict.fromkeys(value.strip().upper() for value in values))
        if any(not re.fullmatch(r"[A-Z]{3}", value, flags=re.ASCII) for value in normalized):
            raise ValueError("Discovery origins must be three-letter airport codes")
        return normalized


class RouteCandidateBatch(BaseModel):
    routes: list[str] = Field(min_length=1, max_length=3000)

    @field_validator("routes")
    @classmethod
    def valid_routes(cls, values):
        normalized = list(dict.fromkeys(value.strip().upper() for value in values))
        if any(not re.fullmatch(r"[A-Z]{3}-[A-Z]{3}", value, flags=re.ASCII)
               or value[:3] == value[4:] for value in normalized):
            raise ValueError("Candidate routes must be distinct airport pairs such as DFW-LAS")
        return normalized


class RouteCatalogUpdate(BaseModel):
    enabled: bool


class FlagsUpdate(BaseModel):
    maintenance: bool
    calendar_enabled: bool = True


class ChannelFlagsUpdate(BaseModel):
    discord: bool = False
    email: bool = False
    browser_push: bool = False


class NotificationPreferencesInput(BaseModel):
    email_address: str | None = Field(default=None, max_length=254)
    email_enabled: bool = False
    push_enabled: bool = False
    timezone: str = Field(default="America/Chicago", max_length=64)
    quiet_start: int = Field(default=22, ge=0, le=23)
    quiet_end: int = Field(default=8, ge=0, le=23)
    cooldown_minutes: int = Field(default=30, ge=5, le=1440)

    @model_validator(mode="after")
    def validate_address_and_timezone(self):
        if self.email_address is not None and not re.fullmatch(
                r"[^\s@]{1,64}@[^\s@.]+(?:\.[^\s@.]+)+", self.email_address):
            raise ValueError("Enter a valid email address")
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError:
            raise ValueError("Use an IANA timezone name") from None
        if self.email_enabled and not self.email_address:
            raise ValueError("An email address is required before opting in")
        return self


class PushSubscriptionInput(BaseModel):
    endpoint: str = Field(min_length=20, max_length=2048)
    keys: dict[str, str]

    @model_validator(mode="after")
    def validate_subscription(self):
        from urllib.parse import urlsplit
        from .delivery import PUSH_HOSTS
        parsed = urlsplit(self.endpoint)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (parsed.scheme != "https" or not any(host == allowed or host.endswith("." + allowed)
                                                for allowed in PUSH_HOSTS)
                or set(self.keys) != {"p256dh", "auth"}
                or any(not 8 <= len(value) <= 256 for value in self.keys.values())):
            raise ValueError("Invalid supported browser push subscription")
        return self


def provider_public(row):
    return {"id": row.id, "name": row.name, "kind": row.kind,
            "capabilities": row.capabilities, "limits": row.limits,
            "options": row.options,
            "credential_configured": bool(row.credential_ciphertext),
            "enabled": row.enabled, "runtime_available": False,
            "authorization_reference": row.approved_by, "updated_at": row.updated_at}


def encrypt_provider_credential(value):
    encryptor = secret_cipher()
    if encryptor is None:
        raise RuntimeError("Install the provider encryption key before saving credentials")
    return encryptor.encrypt(value.encode()).decode()


def runtime_channel_ready(channel):
    if os.getenv("NOTIFICATION_EGRESS_ENABLED", "false").lower() != "true":
        return False
    if channel == "discord":
        return bool(secret_cipher("DISCORD_ENCRYPTION_KEY_FILE"))
    if channel == "email":
        from .delivery import email_ready
        return email_ready()
    if channel == "browser_push":
        from .delivery import push_ready
        return push_ready()
    return False


def _contains_secret_key(value):
    if isinstance(value, dict):
        return any(any(word in str(key).lower() for word in ("secret", "token", "password", "credential"))
                   or str(key).lower().endswith("key") or _contains_secret_key(child)
                   for key, child in value.items())
    if isinstance(value, list):
        return any(_contains_secret_key(child) for child in value)
    return False
