from datetime import UTC, datetime, timedelta
import json

from cryptography.fernet import Fernet
from sqlalchemy import select

from farewander.discord import drain, protect, schedule_webhook
from farewander.storage import DiscordJob, DiscordWebhook, ScanRun, User
from farewander.worker import deliver_notifications_once


def discord_user(client, monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DISCORD_ENCRYPTION_KEY", key)
    monkeypatch.setenv("NOTIFICATION_EGRESS_ENABLED", "true")
    auth = client.post("/api/auth/register", json={"username": "delivery-user",
                                                    "password": "test-passphrase-for-delivery-23"})
    headers = {"X-CSRF-Token": auth.json()["csrf_token"]}
    with client.app.state.sessions() as db:
        user_id = db.scalar(select(User.id).where(User.username == "delivery-user"))
    address = "https://discord.com/api/webhooks/" + "1" * 18 + "/" + "a" * 48
    enabled = client.put("/api/admin/notifications", headers={
        "Authorization": "Bearer " + "test-admin-" + "a" * 32,
    }, json={"discord": True, "email": False, "browser_push": False})
    assert enabled.status_code == 200
    webhook = client.post("/api/discord/webhooks", headers=headers, json={
        "name": "Private test", "webhook": address, "cooldown_minutes": 30,
    })
    assert webhook.status_code == 201
    return headers, address, webhook.json()["id"], user_id


def test_webhook_test_wakes_delivery_queue_without_queuing_a_scan(client, monkeypatch):
    headers, _address, webhook_id, _user_id = discord_user(client, monkeypatch)

    class WakeQueue:
        def __init__(self):
            self.items = []

        def rpush(self, key, value):
            self.items.append((key, value))

    wake_queue = WakeQueue()
    client.app.state.cache.redis = wake_queue
    response = client.post(f"/api/discord/webhooks/{webhook_id}/test", headers=headers)
    assert response.status_code == 202
    assert wake_queue.items == [("farewander:notification:requests", "deliver")]
    assert client.get("/api/notifications/history").status_code == 200
    with client.app.state.sessions() as db:
        job = db.get(DiscordJob, response.json()["job_id"])
        assert job and job.state == "pending"
        assert job.webhook_id == webhook_id
        test_payload = json.loads(job.content)
        assert test_payload["allowed_mentions"] == {"parse": []}
        assert test_payload["embeds"][0]["title"] == "FareWander test notification"
        assert test_payload["embeds"][0]["timestamp"].endswith("Z")
        assert db.scalar(select(ScanRun.id)) is None


def test_read_only_validation_is_owner_scoped_and_does_not_queue_delivery(client, monkeypatch):
    headers, _address, webhook_id, _user_id = discord_user(client, monkeypatch)
    calls = []
    monkeypatch.setattr("farewander.main.validate_webhook", lambda url: calls.append(url) or
                        (True, {"category": "valid", "http_status": 200}))
    response = client.post(f"/api/discord/webhooks/{webhook_id}/validate", headers=headers)
    assert response.status_code == 200
    assert response.json()["valid"] is True
    assert response.json()["diagnostic"]["category"] == "valid"
    assert calls and "discord.com/api/webhooks/" in calls[0]
    with client.app.state.sessions() as db:
        assert db.scalar(select(DiscordJob.id)) is None

    second = client.post("/api/auth/register", json={"username": "other-owner",
                           "password": "another-test-passphrase-24"})
    denied = client.post(f"/api/discord/webhooks/{webhook_id}/validate", headers={
        "X-CSRF-Token": second.json()["csrf_token"]})
    assert denied.status_code == 404


def test_delivery_loop_is_independent_of_flight_provider(client, monkeypatch):
    monkeypatch.setattr("farewander.worker.drain", lambda db, now: 0)
    monkeypatch.setattr("farewander.worker.drain_deliveries", lambda db, now: 0)
    monkeypatch.setattr("farewander.worker.make_provider_pool",
                        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("flight provider called")))
    assert deliver_notifications_once(client.app.state.sessions) == 0


def test_expired_jobs_are_retained_as_expired_and_never_sent(client, monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DISCORD_ENCRYPTION_KEY", key)
    url = "https://discord.com/api/webhooks/" + "2" * 18 + "/" + "b" * 48
    now = datetime.now(UTC)
    with client.app.state.sessions() as db:
        db.add(User(id="expired-user", username="expired-user", password="not-used"))
        webhook = DiscordWebhook(id="old-hook", user_id="expired-user", name="old", encrypted_url=protect(url),
                                 enabled=True, cooldown_minutes=30, last_test=0, last_delivery=0, status="queued")
        job = DiscordJob(id="expired-job", user_id="expired-user", webhook_id=webhook.id,
                         content="previous explicit test", created=int((now - timedelta(hours=3)).timestamp()),
                         state="pending")
        db.add_all([webhook, job])
        db.commit()
        calls = []
        assert drain(db, now, lambda *_args: calls.append(True) or True) == 0
        saved = db.get(DiscordJob, "expired-job")
        assert saved.state == "expired"
        assert saved.failure_code == "delivery_expired"
        assert saved.completed_at and not calls


def test_failure_status_is_sanitized_and_timestamped(client, monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DISCORD_ENCRYPTION_KEY", key)
    url = "https://discord.com/api/webhooks/" + "3" * 18 + "/" + "c" * 48
    now = datetime.now(UTC)
    with client.app.state.sessions() as db:
        db.add(User(id="failure-user", username="failure-user", password="not-used"))
        webhook = DiscordWebhook(id="failure-hook", user_id="failure-user", name="failure", encrypted_url=protect(url),
                                 enabled=True, cooldown_minutes=30, last_test=0, last_delivery=0, status="ready")
        db.add(webhook)
        db.commit()
        ident = schedule_webhook(db, webhook, now, "test")
        assert ident
        assert drain(db, now, lambda *_args: (False, "discord_http_403")) == 0
        saved = db.get(DiscordJob, ident)
        assert saved.state == "failed"
        assert saved.failure_code == "discord_http_403"
        assert saved.completed_at
        assert url not in saved.failure_code
