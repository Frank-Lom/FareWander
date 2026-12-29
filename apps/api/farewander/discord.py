"""Opt-in Discord delivery. Outbound traffic goes only to the fixed Discord API."""
import json
import os
import re
from pathlib import Path
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import delete, select, update

from .models import WishInput
from .notifications import is_quiet
from .storage import DiscordChannel, DiscordJob, DiscordWebhook, Wish

WEBHOOK = re.compile(r"https://discord\.com/api/webhooks/([0-9]{16,22})/([A-Za-z0-9_-]{32,150})\Z")


class DiscordSettings(BaseModel):
    webhook: SecretStr | None = None
    cooldown_minutes: int = Field(default=30, ge=5, le=1440)


class DiscordWebhookInput(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")
    webhook: SecretStr
    cooldown_minutes: int = Field(default=30, ge=5, le=1440)


class DiscordWebhookUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80,
                             pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")
    webhook: SecretStr | None = None
    enabled: bool | None = None
    cooldown_minutes: int | None = Field(default=None, ge=5, le=1440)


def cipher():
    try:
        path = os.getenv("DISCORD_ENCRYPTION_KEY_FILE")
        key = Path(path).read_bytes().strip() if path else os.getenv("DISCORD_ENCRYPTION_KEY", "").encode()
        return Fernet(key) if key else None
    except (OSError, ValueError):
        return None


def protect(url):
    if not WEBHOOK.fullmatch(url):
        raise ValueError("Use a Discord webhook URL from discord.com")
    encryptor = cipher()
    if encryptor is None:
        raise RuntimeError("Discord delivery is disabled by the operator")
    return encryptor.encrypt(url.encode()).decode()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send_message(url, content):
    if not WEBHOOK.fullmatch(url):
        return False
    request = Request(url + "?wait=true", method="POST", headers={"Content-Type": "application/json"},
                      data=json.dumps({"content": content, "allowed_mentions": {"parse": []}}).encode())
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=5) as response:
            return 200 <= response.status < 300
    except (URLError, OSError, ValueError):
        # Exceptions can contain the webhook token. Expose only the outcome.
        return False


def schedule(db, channel, now, content, *, wish_id=None, ident=None):
    timestamp = int(now.timestamp())
    if wish_id is None:
        if timestamp - channel.last_test < 60:
            return False
        channel.last_test = timestamp
    else:
        if timestamp - channel.last_delivery < channel.cooldown_minutes * 60:
            return False
        pending = db.scalar(select(DiscordJob.id).where(
            DiscordJob.user_id == channel.user_id, DiscordJob.wish_id.is_not(None),
            DiscordJob.state == "pending", DiscordJob.created >= timestamp - 7200).limit(1))
        if pending:
            return False
    job_id = ident or uuid4().hex
    if db.get(DiscordJob, job_id):
        return False
    channel.status = "queued"
    db.add(DiscordJob(id=job_id, user_id=channel.user_id, wish_id=wish_id,
                      content=content, created=timestamp))
    db.commit()
    return True


def schedule_webhook(db, endpoint, now, content, *, wish_id=None, ident=None):
    timestamp = int(now.timestamp())
    if wish_id is None:
        if timestamp - endpoint.last_test < 60:
            return False
        endpoint.last_test = timestamp
    else:
        if timestamp - endpoint.last_delivery < endpoint.cooldown_minutes * 60:
            return False
        pending = db.scalar(select(DiscordJob.id).where(
            DiscordJob.webhook_id == endpoint.id, DiscordJob.wish_id.is_not(None),
            DiscordJob.state == "pending", DiscordJob.created >= timestamp - 7200).limit(1))
        if pending:
            return False
    job_id = ident or uuid4().hex
    if db.get(DiscordJob, job_id):
        return False
    endpoint.status = "queued"
    db.add(DiscordJob(id=job_id, user_id=endpoint.user_id, content=content,
                      created=timestamp, wish_id=wish_id, webhook_id=endpoint.id))
    db.commit()
    return True


def trip_message(payload):
    cents = payload["indicative_total_cents"]
    price = "unknown" if cents is None else f"${cents // 100}.{cents % 100:02d} USD"
    label = "FareWander DEMO" if payload.get("demo", True) else "FareWander unverified observation"
    award = (f" · {payload['award_miles_party']} miles for party" if payload.get("award_miles_party") else "")
    return (
        f"{label} · {payload['origin']} → {payload['destination']} · {payload['party']} travelers{award}\n"
        f"Depart: {payload['outbound_at']} · Return: {payload['return_at'] or 'none'}\n"
        f"Return status: {payload['return_status'].replace('_', ' ')}\n"
        f"Party flight subtotal: {price}. {payload['fees']}.\n"
        f"Source: {payload['source']} · Observed: {payload['observed_at']}\n"
        f"Source: {payload.get('source', 'fixture')}. Not a reservation. Recheck with the supplier. "
        "https://www.flyfrontier.com/deals/gowild-pass/"
    )


def drain(db, now, transport=send_message):
    encryptor = cipher()
    if encryptor is None:
        return 0
    timestamp = int(now.timestamp())
    db.execute(delete(DiscordJob).where(DiscordJob.created < timestamp - 7200))
    db.commit()
    candidates = db.scalars(select(DiscordJob.id).where(
        DiscordJob.state == "pending").order_by(DiscordJob.created).limit(4)).all()
    sent = 0
    for ident in candidates:
        # Claim atomically before network I/O. Ambiguous failures never retry,
        # since a timed-out POST may already have delivered the message.
        claimed = db.execute(update(DiscordJob).where(
            DiscordJob.id == ident, DiscordJob.state == "pending").values(state="claimed")).rowcount
        db.commit()
        if not claimed:
            continue
        job = db.get(DiscordJob, ident)
        if job is None:
            continue
        channel = db.get(DiscordChannel, job.user_id) if job.webhook_id is None else None
        endpoint = db.get(DiscordWebhook, job.webhook_id) if job.webhook_id else None
        target = endpoint or channel
        if target is None or (endpoint is not None and (endpoint.user_id != job.user_id or not endpoint.enabled)):
            job.state = "cancelled"
            db.commit()
            continue
        if job.wish_id is not None:
            wish = db.get(Wish, job.wish_id)
            rule = WishInput.model_validate(wish.payload).alerts if wish and wish.user_id == job.user_id else None
            if (not rule or not rule.enabled or not rule.discord or is_quiet(rule, now)
                    or (rule.discord_webhook_ids and job.webhook_id not in rule.discord_webhook_ids)
                    or timestamp - target.last_delivery < target.cooldown_minutes * 60):
                job.state = "cancelled"
                db.commit()
                continue
            target.last_delivery = timestamp
        try:
            url = encryptor.decrypt(target.encrypted_url.encode()).decode()
        except (InvalidToken, UnicodeError):
            url = ""
        delivered = bool(url and transport(url, job.content))
        target.status = "delivered" if delivered else "failed"
        job.state = target.status
        sent += int(delivered)
        db.commit()
    return sent
