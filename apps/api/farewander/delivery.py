"""Opt-in email and browser push transports with bounded, non-retrying delivery."""
import json
import os
import smtplib
import ssl
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from email.message import EmailMessage
from pathlib import Path

from sqlalchemy import delete, func, select, update
from .admin import secret_cipher
from .models import AlertRule, WishInput
from .notifications import is_quiet, preview
from .storage import DeliveryJob, DiscordJob, NotificationPreference, PushSubscription, RuntimeSetting, Wish

PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com")


def email_ready():
    path = os.getenv("SMTP_PASSWORD_FILE")
    return bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_FROM") and path and Path(path).is_file())


def send_email(recipient, subject, content):
    if not email_ready():
        return False, "email_not_configured"
    try:
        password = Path(os.environ["SMTP_PASSWORD_FILE"]).read_text().strip()
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = os.environ["SMTP_FROM"], recipient, subject
        message.set_content(content)
        host = os.environ["SMTP_HOST"]
        port = int(os.getenv("SMTP_PORT", "587"))
        timeout = 5
        context = ssl.create_default_context()
        with smtplib.SMTP(host, port, timeout=timeout) as client:
            client.ehlo()
            client.starttls(context=context)
            client.ehlo()
            username = os.getenv("SMTP_USERNAME")
            if username:
                client.login(username, password)
            client.send_message(message)
        return True, None
    except (OSError, ValueError, smtplib.SMTPException):
        return False, "smtp_delivery_failed"


def push_ready():
    return bool(os.getenv("WEBPUSH_PUBLIC_KEY") and os.getenv("WEBPUSH_PRIVATE_KEY_FILE")
                and Path(os.getenv("WEBPUSH_PRIVATE_KEY_FILE", "/missing")).is_file()
                and secret_cipher("NOTIFICATION_ENCRYPTION_KEY_FILE"))


def send_push(ciphertext, content):
    if not push_ready():
        return False, "push_not_configured", False
    encryptor = secret_cipher("NOTIFICATION_ENCRYPTION_KEY_FILE")
    try:
        info = json.loads(encryptor.decrypt(ciphertext.encode()))
        endpoint = info["endpoint"]
        from urllib.parse import urlsplit
        host = (urlsplit(endpoint).hostname or "").lower().rstrip(".")
        if not any(host == allowed or host.endswith("." + allowed) for allowed in PUSH_HOSTS):
            return False, "push_endpoint_rejected", True
        from pywebpush import webpush
        private_key = Path(os.environ["WEBPUSH_PRIVATE_KEY_FILE"]).read_text().strip()
        webpush(subscription_info=info, data=json.dumps({"title": "FareWander fare observation", "body": content}),
                vapid_private_key=private_key,
                vapid_claims={"sub": os.getenv("WEBPUSH_SUBJECT", "mailto:admin@farewander.net")},
                ttl=60, requests_kwargs={"timeout": 5})
        return True, None, False
    except Exception as exc:
        # Do not leak endpoint tokens, private keys, or remote response bodies.
        status = getattr(getattr(exc, "response", None), "status_code", None)
        expired = status in {404, 410}
        return False, "push_subscription_expired" if expired else "push_delivery_failed", expired


def queue_for_wish(db, wish, trip, now, channels):
    rule = WishInput.model_validate(wish.payload).alerts
    pref = db.get(NotificationPreference, wish.user_id)
    if pref is None:
        return 0
    details = preview(trip)
    city = f"{details['origin']} → {details['destination']}"
    cents = details["indicative_total_cents"]
    price = "unknown total" if cents is None else f"${cents // 100}.{cents % 100:02d} total"
    label = "FareWander DEMO match" if details.get("demo", True) else "FareWander unverified provider observation"
    award = (f"; {details['award_miles_party']} miles for party"
             if details.get("award_miles_party") else "")
    body = (f"{label}: {city}; depart {details['outbound_at']}; "
            f"return {details['return_at'] or 'not included'}; {details['party']} travelers; {price}. "
            f"Source {details.get('source', 'fixture')}{award}. not verified or bookable; confirm directly with the supplier.")
    stamp, queued = int(now.timestamp()), 0
    app_settings = db.get(RuntimeSetting, "application_settings")
    hourly_limit = int((app_settings.value if app_settings else {}).get("notification_limit_per_hour", 20))
    lower_bound = (now - timedelta(hours=1)).isoformat()
    recent_email_push = db.scalar(select(func.count(DeliveryJob.id)).where(
        DeliveryJob.user_id == wish.user_id, DeliveryJob.created_at >= lower_bound,
        DeliveryJob.status.in_(["pending", "sending", "delivered"]))) or 0
    recent_discord = db.scalar(select(func.count(DiscordJob.id)).where(
        DiscordJob.user_id == wish.user_id, DiscordJob.created >= stamp - 3600,
        DiscordJob.state.in_(["pending", "claimed", "delivered"]))) or 0
    remaining_budget = max(0, hourly_limit - recent_email_push - recent_discord)
    if not remaining_budget:
        return 0
    push_exists = db.scalar(select(PushSubscription.id).where(
        PushSubscription.user_id == wish.user_id).limit(1))
    candidates = (("email", rule.email and pref.email_enabled and bool(pref.email_address),
                   pref.last_email_delivery),
                  ("browser_push", rule.browser_push and pref.push_enabled and bool(push_exists),
                   pref.last_push_delivery))
    for channel, opted, last in candidates:
        if remaining_budget <= 0:
            break
        preference_rule = AlertRule(enabled=True, timezone=pref.timezone,
                                    quiet_start=pref.quiet_start, quiet_end=pref.quiet_end)
        if not channels.get(channel, False) or not opted or is_quiet(rule, now) or is_quiet(preference_rule, now):
            continue
        if stamp - last < pref.cooldown_minutes * 60:
            continue
        pending = db.scalar(select(DeliveryJob.id).where(
            DeliveryJob.user_id == wish.user_id, DeliveryJob.channel == channel,
            DeliveryJob.status.in_(["pending", "sending"]),
            DeliveryJob.created_at >= (now - timedelta(minutes=pref.cooldown_minutes)).isoformat()).limit(1))
        if pending:
            continue
        event_key = sha256(f"{wish.id}:{trip.id}:{trip.total_cents}".encode()).hexdigest()
        ident = sha256(f"{wish.user_id}:{channel}:{event_key}".encode()).hexdigest()
        if db.get(DeliveryJob, ident):
            continue
        db.add(DeliveryJob(id=ident, user_id=wish.user_id, wish_id=wish.id, channel=channel,
                           event_key=event_key, subject=f"{label}: {city}", content=body,
                           created_at=now.astimezone(UTC).isoformat(), status="pending"))
        queued += 1
        remaining_budget -= 1
    if queued:
        db.commit()
    return queued


def drain_deliveries(db, now=None, *, email_transport=send_email, push_transport=send_push, limit=8):
    now = now or datetime.now(UTC)
    channels_row = db.get(RuntimeSetting, "notification_channels")
    channels = channels_row.value if channels_row else {}
    if os.getenv("NOTIFICATION_EGRESS_ENABLED", "false").lower() != "true":
        return 0
    db.execute(delete(DeliveryJob).where(DeliveryJob.created_at < (now - timedelta(days=30)).isoformat()))
    db.commit()
    candidates = db.scalars(select(DeliveryJob.id).where(DeliveryJob.status == "pending")
                            .order_by(DeliveryJob.created_at).limit(min(20, max(1, limit)))).all()
    delivered = 0
    for ident in candidates:
        claimed = db.execute(update(DeliveryJob).where(
            DeliveryJob.id == ident, DeliveryJob.status == "pending").values(status="sending")).rowcount
        db.commit()
        if not claimed:
            continue
        job = db.get(DeliveryJob, ident)
        pref = db.get(NotificationPreference, job.user_id) if job else None
        wish = db.get(Wish, job.wish_id) if job and job.wish_id else None
        if not job or not pref or (job.wish_id is not None and not wish):
            if job:
                job.status, job.failure_code = "cancelled", "recipient_or_wish_unavailable"
                db.commit()
            continue
        rule = WishInput.model_validate(wish.payload).alerts if wish else None
        preference_rule = AlertRule(enabled=True, timezone=pref.timezone,
                                    quiet_start=pref.quiet_start, quiet_end=pref.quiet_end)
        if ((rule and is_quiet(rule, now)) or (wish and is_quiet(preference_rule, now))
                or not channels.get(job.channel, False)):
            job.status, job.failure_code = "cancelled", "preference_or_quiet_hours"
            db.commit()
            continue
        ok, failure = False, "channel_unavailable"
        if job.channel == "email" and pref.email_enabled and pref.email_address and email_ready():
            ok, failure = email_transport(pref.email_address, job.subject, job.content)
        elif job.channel == "browser_push" and pref.push_enabled and push_ready():
            subscriptions = db.scalars(select(PushSubscription).where(
                PushSubscription.user_id == job.user_id).limit(10)).all()
            outcomes = [push_transport(row.ciphertext, job.content) for row in subscriptions]
            ok = any(item[0] for item in outcomes)
            failure = None if ok else (outcomes[0][1] if outcomes else "push_subscription_missing")
            for row, outcome in zip(subscriptions, outcomes):
                if outcome[2]:
                    db.delete(row)
        if ok:
            job.status, job.failure_code = "delivered", None
            stamp = int(now.timestamp())
            if job.channel == "email":
                pref.last_email_delivery = stamp
            else:
                pref.last_push_delivery = stamp
            delivered += 1
        else:
            job.status, job.failure_code = "failed", failure or "delivery_failed"
        db.commit()
    return delivered
