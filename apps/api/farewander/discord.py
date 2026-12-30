"""Opt-in Discord delivery. Outbound traffic goes only to the fixed Discord API."""
import json
import os
import re
import socket
import ssl
import urllib.parse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import delete, or_, select, update

from .models import WishInput
from .notifications import is_quiet
from .storage import DiscordChannel, DiscordJob, DiscordWebhook, Wish

WEBHOOK = re.compile(r"https://discord\.com/api/webhooks/([0-9]{16,22})/([A-Za-z0-9_-]{32,150})\Z")


def user_agent():
    version = re.sub(r"[^A-Za-z0-9.+_-]", "", os.getenv("APP_VERSION", "0.1.0"))[:32] or "0.1.0"
    return f"DiscordBot (https://github.com/Frank-Lom/FareWander, {version})"


def _diagnostic(status=None, headers=None, body=b"", category=None, stage="webhook_execute"):
    headers = headers or {}
    get = headers.get if hasattr(headers, "get") else lambda _key, default=None: default
    content_type = str(get("Content-Type", ""))[:100]
    content_type = content_type if re.fullmatch(r"[A-Za-z0-9.+/_;= -]*", content_type) else ""
    ray = str(get("CF-Ray", ""))[:80]
    ray = ray if re.fullmatch(r"[A-Za-z0-9-]+", ray) else None
    retry = str(get("Retry-After", ""))[:80]
    retry = retry if re.fullmatch(r"[A-Za-z0-9.,:+ -]+", retry) else None
    code = None
    if "json" in content_type.lower() and body:
        try:
            value = json.loads(body[:4096])
            candidate = value.get("code") if isinstance(value, dict) else None
            if isinstance(candidate, int) and not isinstance(candidate, bool):
                code = candidate
        except (ValueError, UnicodeError, AttributeError):
            pass
    if category is None:
        if status == 429:
            category = "rate_limited"
        elif status in (401, 404) or code in (10015, 50027):
            category = "invalid_or_deleted_webhook"
        elif status == 403 and code in (50001, 50013):
            category = "missing_permissions"
        elif code == 50035:
            category = "invalid_payload"
        elif status in (403, 406) and (ray or "text/html" in content_type.lower()):
            category = "cloudflare_rejection"
        elif status in (400, 406, 422):
            category = "invalid_payload"
        elif status == 403:
            category = "upstream_forbidden"
        elif status is not None:
            category = "upstream_server_error" if status >= 500 else "upstream_error"
    result = {"category": category, "request_stage": stage}
    if status is not None:
        result["http_status"] = int(status)
    if code is not None:
        result["discord_code"] = code
    if content_type:
        result["content_type"] = content_type
    if ray:
        result["cloudflare_ray_id"] = ray
    if retry:
        result["retry_after"] = retry
    return result


def _failure_code(diagnostic):
    return {
        "invalid_or_deleted_webhook": "discord_webhook_invalid",
        "missing_permissions": "discord_missing_permissions",
        "invalid_payload": "discord_invalid_payload",
        "rate_limited": "discord_rate_limited",
        "cloudflare_rejection": "discord_cloudflare_rejection",
        "upstream_forbidden": "discord_forbidden",
        "upstream_server_error": "discord_server_error",
        "dns_resolution_failed": "dns_resolution_failed",
        "tls_failure": "tls_failure",
        "delivery_timeout": "delivery_timeout",
        "network_failure": "network_failure",
    }.get(diagnostic.get("category"), "discord_delivery_failed")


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


def _payload(content):
    try:
        value = json.loads(content)
    except (TypeError, ValueError):
        value = {"content": str(content)}
    if not isinstance(value, dict):
        value = {"content": str(content)}
    value["allowed_mentions"] = {"parse": []}
    return value


def _open_request(url, method):
    return Request(url, method=method, headers={"Content-Type": "application/json", "User-Agent": user_agent()})


def validate_webhook(url):
    """Read-only GET validation; never executes/sends a webhook message."""
    if not WEBHOOK.fullmatch(url):
        return False, {"category": "invalid_webhook_format"}
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(_open_request(url, "GET"), timeout=5) as response:
            if 200 <= response.status < 300:
                return True, {"category": "valid", "request_stage": "webhook_validate", "http_status": int(response.status)}
            return False, _diagnostic(response.status, response.headers, stage="webhook_validate")
    except HTTPError as exc:
        try:
            body = exc.read(4096)
        except OSError:
            body = b""
        return False, _diagnostic(exc.code, exc.headers, body, stage="webhook_validate")
    except URLError as exc:
        reason = exc.reason
        category = ("dns_resolution_failed" if isinstance(reason, socket.gaierror) else
                    "tls_failure" if isinstance(reason, ssl.SSLError) else
                    "delivery_timeout" if isinstance(reason, (TimeoutError, socket.timeout)) else "network_failure")
        return False, {"category": category, "request_stage": "webhook_validate"}
    except (OSError, ValueError):
        return False, {"category": "network_failure", "request_stage": "webhook_validate"}


def send_message(url, content):
    if not WEBHOOK.fullmatch(url):
        return False, {"category": "invalid_webhook_format"}
    request = _open_request(url + "?wait=true", "POST")
    request.data = json.dumps(_payload(content), separators=(",", ":")).encode()
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=5) as response:
            if 200 <= response.status < 300:
                return True, None
            return False, _diagnostic(response.status, response.headers)
    except HTTPError as exc:
        # Read a small JSON error only to extract its numeric code. Never retain its body.
        try:
            body = exc.read(4096)
        except OSError:
            body = b""
        return False, _diagnostic(exc.code, exc.headers, body)
    except URLError as exc:
        reason = exc.reason
        if isinstance(reason, socket.gaierror):
            return False, {"category": "dns_resolution_failed", "request_stage": "webhook_execute"}
        if isinstance(reason, ssl.SSLError):
            return False, {"category": "tls_failure", "request_stage": "webhook_execute"}
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return False, {"category": "delivery_timeout", "request_stage": "webhook_execute"}
        return False, {"category": "network_failure", "request_stage": "webhook_execute"}
    except socket.gaierror:
        return False, {"category": "dns_resolution_failed", "request_stage": "webhook_execute"}
    except ssl.SSLError:
        return False, {"category": "tls_failure", "request_stage": "webhook_execute"}
    except (TimeoutError, socket.timeout):
        return False, {"category": "delivery_timeout", "request_stage": "webhook_execute"}
    except (OSError, ValueError):
        return False, {"category": "network_failure", "request_stage": "webhook_execute"}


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
        return None
    channel.status = "queued"
    db.add(DiscordJob(id=job_id, user_id=channel.user_id, wish_id=wish_id,
                      content=content, created=timestamp, updated_at=now.isoformat()))
    db.commit()
    return job_id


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
        return None
    endpoint.status = "queued"
    db.add(DiscordJob(id=job_id, user_id=endpoint.user_id, content=content,
                      created=timestamp, wish_id=wish_id, webhook_id=endpoint.id,
                      updated_at=now.isoformat()))
    db.commit()
    return job_id


def trip_message(payload, *, test=False):
    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    if test:
        embed = {"title": "FareWander test notification", "description": "Your Discord webhook is connected. This message was requested from FareWander.",
                 "color": 0x1E5141, "timestamp": now, "footer": {"text": "FareWander · explicit test"}}
    else:
        party_total = payload.get("indicative_total_cents")
        per_person = payload.get("per_person_cents")
        def money(cents):
            return "Not reported" if cents is None else f"${cents / 100:.2f} USD"
        tier = (payload.get("fare_tier") or "unknown").replace("_", " ").title()
        outbound = f"{payload.get('outbound_at', 'Unknown')} – {payload.get('outbound_arrival_at', 'Unknown')}"
        ret = "No return observed" if not payload.get("return_at") else f"{payload['return_at']} – {payload.get('return_arrival_at') or 'Unknown'}"
        status = "DEMO · synthetic example" if payload.get("demo", True) else "Unofficial provider observation · recheck before booking"
        def frontier_url(value):
            try:
                parsed = urllib.parse.urlsplit(value or "")
                return value if parsed.scheme == "https" and parsed.hostname and (
                    parsed.hostname == "flyfrontier.com" or parsed.hostname.endswith(".flyfrontier.com")) else None
            except ValueError:
                return None
        out_link = frontier_url(payload.get("outbound_booking_url"))
        return_link = frontier_url(payload.get("return_booking_url"))
        fields = [
            {"name": "Fare", "value": tier, "inline": True},
            {"name": "Per person", "value": money(per_person), "inline": True},
            {"name": "Party total", "value": money(party_total), "inline": True},
            {"name": "Outbound", "value": outbound, "inline": False},
            {"name": "Return", "value": ret, "inline": False},
            {"name": "Stay", "value": f"{payload.get('stay_hours')} hours" if payload.get("stay_hours") is not None else "Unknown", "inline": True},
            {"name": "Observed", "value": payload.get("observed_at", "Unknown"), "inline": True},
            {"name": "Freshness", "value": payload.get("observation_freshness", "not calculated"), "inline": True},
        ]
        if payload.get("return_observed_at"):
            fields.append({"name": "Return observation", "value": payload["return_observed_at"], "inline": True})
        if payload.get("award_miles_party"):
            fields.append({"name": "Award", "value": f"{payload['award_miles_party']} miles party total; {payload.get('fees', 'fees not reported')}", "inline": False})
        if out_link:
            fields.append({"name": "Recheck outbound", "value": f"[Frontier itinerary]({out_link})", "inline": True})
        if return_link:
            fields.append({"name": "Recheck return", "value": f"[Frontier itinerary]({return_link})", "inline": True})
        embed = {"title": f"{payload.get('origin', '?')} → {payload.get('destination', '?')} · {payload.get('party', '?')} travelers",
                 "description": status, "color": 0x1E5141, "fields": fields[:25],
                 "footer": {"text": f"FareWander · {payload.get('source', 'source unknown')} · not a reservation"}, "timestamp": now}
    return json.dumps({"embeds": [embed], "allowed_mentions": {"parse": []}}, separators=(",", ":"))


def expire_and_trim(db, now):
    timestamp = int(now.timestamp())
    stamp = now.isoformat()
    db.execute(update(DiscordJob).where(
        DiscordJob.state == "pending", DiscordJob.created < timestamp - 7200
    ).values(state="expired", failure_code="delivery_expired", updated_at=stamp, completed_at=stamp))
    # An interrupted POST has an ambiguous outcome. Record it and never retry.
    db.execute(update(DiscordJob).where(
        DiscordJob.state.in_(("sending", "claimed")),
        or_(DiscordJob.updated_at < (now - timedelta(minutes=10)).isoformat(),
            (DiscordJob.updated_at.is_(None) & (DiscordJob.created < timestamp - 600)))
    ).values(state="failed", failure_code="delivery_outcome_unknown",
             updated_at=stamp, completed_at=stamp))
    db.execute(delete(DiscordJob).where(
        DiscordJob.state.in_(("delivered", "failed", "expired", "cancelled")),
        DiscordJob.completed_at < (now - timedelta(days=30)).isoformat()))
    db.commit()
    # Bulk UPDATEs must be reflected if the caller already loaded this job
    # in its session (for example, while queueing or inspecting a test job).
    db.expire_all()


def drain(db, now, transport=send_message):
    expire_and_trim(db, now)
    encryptor = cipher()
    if encryptor is None:
        return 0
    timestamp = int(now.timestamp())
    stamp = now.isoformat()
    candidates = db.scalars(select(DiscordJob.id).where(
        DiscordJob.state == "pending").order_by(DiscordJob.created).limit(4)).all()
    sent = 0
    for ident in candidates:
        # Claim atomically before network I/O. Ambiguous failures never retry,
        # since a timed-out POST may already have delivered the message.
        claimed = db.execute(update(DiscordJob).where(
            DiscordJob.id == ident, DiscordJob.state == "pending").values(
                state="sending", failure_code=None, updated_at=stamp)).rowcount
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
            job.failure_code = "webhook_unavailable"
            job.updated_at = job.completed_at = datetime.now(UTC).isoformat()
            db.commit()
            continue
        if job.wish_id is not None:
            wish = db.get(Wish, job.wish_id)
            rule = WishInput.model_validate(wish.payload).alerts if wish and wish.user_id == job.user_id else None
            if (not rule or not rule.enabled or not rule.discord or is_quiet(rule, now)
                    or (rule.discord_webhook_ids and job.webhook_id not in rule.discord_webhook_ids)
                    or timestamp - target.last_delivery < target.cooldown_minutes * 60):
                job.state = "cancelled"
                job.failure_code = "watch_preferences_changed"
                job.updated_at = job.completed_at = datetime.now(UTC).isoformat()
                db.commit()
                continue
            target.last_delivery = timestamp
        try:
            url = encryptor.decrypt(target.encrypted_url.encode()).decode()
        except (InvalidToken, UnicodeError):
            url = ""
        outcome = transport(url, job.content) if url else (False, "webhook_unavailable")
        if isinstance(outcome, tuple):
            delivered, failure = bool(outcome[0]), outcome[1]
        else:
            delivered, failure = bool(outcome), (None if outcome else "delivery_failed")
        diagnostic = failure if isinstance(failure, dict) else None
        target.status = "delivered" if delivered else "failed"
        job.state = target.status
        job.failure_code = None if delivered else (_failure_code(diagnostic) if diagnostic else str(failure or "delivery_failed")[:64])
        job.failure_diagnostic = diagnostic
        job.updated_at = job.completed_at = datetime.now(UTC).isoformat()
        sent += int(delivered)
        db.commit()
    return sent
