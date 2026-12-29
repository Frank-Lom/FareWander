from datetime import UTC, datetime

from cryptography.fernet import Fernet
from sqlalchemy import select

from farewander.delivery import drain_deliveries
from farewander.provider_pool import Observation
from farewander.storage import (AdminAudit, DeliveryJob, ObservedRoute, ProviderConfig,
                                PushSubscription, RuntimeSetting, ScanRun, ScanTask, User, Wish)
from farewander.worker import run_once


def admin_headers():
    return {"Authorization": "Bearer test-admin-" + "a" * 32}


def test_admin_provider_config_is_encrypted_redacted_and_never_activates(client, monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("PROVIDER_ENCRYPTION_KEY", key)
    token = "oag-subscription-example-not-real"
    result = client.post("/api/admin/providers", headers=admin_headers(), json={
        "name": "OAG sample", "kind": "oag_schedules", "capabilities": ["schedule"],
        "requests_per_minute": 20, "ttl_seconds": 900, "credential": token,
        "options": {"market": "global"}, "enabled": False,
    })
    assert result.status_code == 201
    assert token not in result.text
    assert "credential_ciphertext" not in result.text
    with client.app.state.sessions() as db:
        saved = db.scalar(select(ProviderConfig))
        assert token not in saved.credential_ciphertext
        assert Fernet(key.encode()).decrypt(saved.credential_ciphertext.encode()).decode() == token
        assert saved.enabled is False
    rejected = client.post("/api/admin/providers", headers=admin_headers(), json={
        "name": "Not active", "kind": "frontier_gowild", "capabilities": ["pass"],
        "requests_per_minute": 1, "ttl_seconds": 60, "enabled": True,
        "authorization_reference": "contract-record-123",
    })
    assert rejected.status_code == 409
    wrong_scope = client.post("/api/admin/providers", headers=admin_headers(), json={
        "name": "Wrong OAG scope", "kind": "oag_schedules", "capabilities": ["paid"],
        "requests_per_minute": 1, "ttl_seconds": 60,
    })
    assert wrong_scope.status_code == 422
    hidden_credential = client.post("/api/admin/providers", headers=admin_headers(), json={
        "name": "Secret in options", "kind": "oag_schedules", "capabilities": ["schedule"],
        "requests_per_minute": 1, "ttl_seconds": 60, "options": {"apiKey": "do-not-store"},
    })
    assert hidden_credential.status_code == 422


def test_admin_dashboard_roles_schedule_scan_and_maintenance(client):
    assert client.get("/api/admin/dashboard").status_code == 401
    dashboard = client.get("/api/admin/dashboard", headers=admin_headers())
    assert dashboard.status_code == 200
    assert dashboard.json()["live_provider_enabled"] is False
    assert dashboard.json()["metrics"]["provider_health"][0]["demo"] is True

    account = client.post("/api/auth/register", json={"username": "roundfour-user", "password": "safe-test-password-123"})
    ident = client.app.state.sessions
    with ident() as db:
        user = db.scalar(select(User).where(User.username == "roundfour-user"))
        user_id = user.id
    changed = client.patch(f"/api/admin/users/{user_id}", headers=admin_headers(), json={"active": False, "role": "user"})
    assert changed.status_code == 200 and changed.json()["active"] is False
    client.cookies.set("fw_session", account.cookies.get("fw_session"), path="/api")
    assert client.get("/api/wishes").status_code == 403
    assert client.patch(f"/api/admin/users/{user_id}", headers=admin_headers(), json={"active": True, "role": "admin"}).json()["role"] == "admin"

    schedule = client.put("/api/admin/schedule", headers=admin_headers(), json={
        "interval_seconds": 3600, "max_wishes_per_run": 12, "history_days": 21, "audit_days": 14,
    })
    assert schedule.status_code == 200 and schedule.json()["interval_seconds"] == 3600
    assert schedule.json()["audit_days"] == 14
    queued = client.post("/api/admin/scans", headers=admin_headers())
    assert queued.status_code == 202
    with ident() as db:
        assert db.get(ScanRun, queued.json()["id"]).status == "queued"
        assert db.scalar(select(AdminAudit).where(AdminAudit.action == "user.updated"))

    enabled = client.put("/api/admin/flags", headers=admin_headers(), json={"maintenance": True})
    assert enabled.status_code == 200
    assert client.post("/api/search", json={"destinations": ["LAS"]}).status_code == 503
    assert client.get("/api/ready").status_code == 200
    assert client.get("/api/admin/dashboard", headers=admin_headers()).status_code == 200
    assert client.put("/api/admin/flags", headers=admin_headers(), json={"maintenance": False}).status_code == 200

    client.post("/api/search", json={"destinations": ["LAS"]})
    hidden_calendar = client.put("/api/admin/flags", headers=admin_headers(), json={
        "maintenance": False, "calendar_enabled": False,
    })
    assert hidden_calendar.status_code == 200
    uncached_query = {"destinations": ["LAS"], "start_date": "2027-02-01", "end_date": "2027-02-02"}
    assert client.post("/api/search", json=uncached_query).json()["calendar"] == []
    assert client.put("/api/admin/flags", headers=admin_headers(), json={
        "maintenance": False, "calendar_enabled": True,
    }).status_code == 200
    assert client.post("/api/search", json=uncached_query).json()["calendar"]


def test_private_worker_consumes_admin_scan_request_and_records_health(client):
    client.put("/api/admin/schedule", headers=admin_headers(), json={
        "interval_seconds": 1800, "max_wishes_per_run": 30,
        "history_days": 30, "audit_days": 1,
    })
    with client.app.state.sessions() as db:
        db.add(AdminAudit(id="old-audit-row", actor="owner-token", action="test",
                          target="test", detail={},
                          created_at=(datetime.now(UTC).replace(year=datetime.now(UTC).year - 1)).isoformat()))
        db.commit()
    requested = client.post("/api/admin/scans", headers=admin_headers()).json()["id"]
    result = run_once(client.app.state.sessions, scan_id=requested)
    assert result["demo"] is True and result["sent"] == 0
    with client.app.state.sessions() as db:
        scan = db.get(ScanRun, requested)
        assert scan.status == "succeeded"
        assert scan.finished_at and scan.scanned == 0
        assert db.scalar(select(ScanRun).where(ScanRun.status == "succeeded"))
        assert db.get(AdminAudit, "old-audit-row") is None


def test_operator_discovery_queue_runs_without_users_and_rotates_candidates(client):
    from types import SimpleNamespace

    class Adapter:
        name = "mock_live_provider"

        def search(self, query):
            raise AssertionError("ProviderPool mock should return a bounded observation")

    class Pool:
        demo = False

        def __init__(self):
            self.calls = []
            self.sources = [SimpleNamespace(adapter=Adapter(),
                                            capabilities=SimpleNamespace(demo=False),
                                            access_blocked=False, retry_at=0,
                                            last_failure_code=None)]

        def _blocked(self, source):
            return False

        def observe(self, query, *, demo):
            self.calls.append(query)
            stamp = datetime.now(UTC).isoformat()
            return [Observation("mock_live_provider", stamp, stamp, [], False, False)], []

    pool = Pool()
    with client.app.state.sessions() as db:
        for destination in ("LAS", "MCO", "DEN", "DTW", "SRQ"):
            db.add(ObservedRoute(id=f"candidate-{destination}", source="operator_supplied",
                                 route_kind="candidate", origin="DFW", destination=destination,
                                 first_seen="2026-12-29T00:00:00+00:00",
                                 last_seen="2026-12-29T00:00:00+00:00", observations=0, enabled=True))
        db.add(RuntimeSetting(key="schedule", value={"interval_seconds": 43200,
            "max_wishes_per_run": 30, "history_days": 30, "audit_days": 90,
            "discovery_enabled": True, "discovery_budget_per_run": 2,
            "discovery_origins": ["DFW"]}, updated_at="2026-12-29T00:00:00+00:00"))
        db.commit()

    first = run_once(client.app.state.sessions, now=datetime(2026, 12, 29, tzinfo=UTC), pool=pool)
    with client.app.state.sessions() as db:
        first_tasks = set(db.scalars(select(ScanTask.destination)).all())
        assert len(first_tasks) == 2
        assert all(task.state == "checked_partial" for task in db.scalars(select(ScanTask)))
        assert db.scalar(select(User.id)) is None
    second = run_once(client.app.state.sessions, now=datetime(2026, 12, 29, 12, tzinfo=UTC), pool=pool)
    with client.app.state.sessions() as db:
        destinations = set(db.scalars(select(ScanTask.destination)).all())
        assert len(destinations) == 4
        assert first_tasks < destinations
    assert {query.start_date for query in pool.calls} == {datetime(2026, 12, 29).date(), datetime(2026, 12, 30).date()}
    assert first["scanned"] == second["scanned"] == 0
    assert first["discovery_scanned"] == second["discovery_scanned"] == 2
    assert len(pool.calls) == 4


def test_candidate_discovery_prioritizes_tomorrow_and_rotates_routes_without_starvation(client):
    from datetime import timedelta
    from types import SimpleNamespace

    class Adapter:
        name = "mock_live_provider"

        def search(self, query):
            raise AssertionError("ProviderPool mock should own observation calls")

    class Pool:
        demo = False

        def __init__(self):
            self.calls = []
            self.sources = [SimpleNamespace(adapter=Adapter(),
                capabilities=SimpleNamespace(demo=False), access_blocked=False,
                retry_at=0, last_failure_code=None)]

        def _blocked(self, source):
            return False

        def observe(self, query, *, demo):
            self.calls.append(query)
            stamp = datetime.now(UTC).isoformat()
            return [Observation("mock_live_provider", stamp, stamp, [], False, False)], []

    pool = Pool()
    origin, destinations = "DFW", ["LAS", "MCO", "DEN", "DTW", "SRQ"]
    with client.app.state.sessions() as db:
        for destination in destinations:
            db.add(ObservedRoute(id=f"coverage-{destination}", source="operator_supplied",
                route_kind="candidate", origin=origin, destination=destination,
                first_seen="2026-12-29T00:00:00+00:00", last_seen="2026-12-29T00:00:00+00:00",
                observations=0, enabled=True))
        db.add(RuntimeSetting(key="schedule", value={"interval_seconds": 43200,
            "max_wishes_per_run": 30, "history_days": 30, "audit_days": 90,
            "discovery_enabled": True, "discovery_catalog_auto_update": False,
            "discovery_budget_per_run": 2, "discovery_origins": ["DFW"]},
            updated_at="2026-12-29T00:00:00+00:00"))
        db.commit()

    start = datetime(2026, 12, 29, tzinfo=UTC)
    for cycle in range(42):
        run_once(client.app.state.sessions, now=start + timedelta(hours=12 * cycle), pool=pool)
    route_dates = {(query.origins[0], query.destinations[0], query.start_date) for query in pool.calls}
    assert {d for _, d, _ in route_dates} == set(destinations)
    assert len(route_dates) >= len(destinations)
    assert all(any(o == origin and d == destination for o, d, _ in route_dates)
               for destination in destinations)
    assert all(day <= datetime(2026, 12, 29).date() + timedelta(days=52)
               for _, _, day in route_dates)


def test_scheduled_wishes_consume_per_run_and_daily_units_before_general_discovery(client):
    from types import SimpleNamespace

    class Adapter:
        name = "mock_wish_provider"
        def plan(self, query): return [(origin, destination, query.start_date)
                                       for origin in query.origins for destination in query.destinations]
        def request_budget(self, query): return 2
        def search(self, query): raise AssertionError("Pool mock owns observations")

    class Pool:
        demo = False
        def __init__(self):
            self.calls = []
            self.sources = [SimpleNamespace(adapter=Adapter(), capabilities=SimpleNamespace(demo=False),
                requests=0, access_blocked=False, retry_at=0, last_failure_code=None)]
        def _blocked(self, source): return False
        def observe(self, query, *, demo):
            self.calls.append(query)
            self.sources[0].requests += 1
            stamp = datetime.now(UTC).isoformat()
            return [Observation("mock_wish_provider", stamp, stamp, [], False, False)], []

    pool = Pool()
    now = datetime(2026, 12, 30, tzinfo=UTC)
    with client.app.state.sessions() as db:
        user = User(id="budget-wish-user", username="budget-wish-user", password="unused-test-hash")
        db.add(user)
        for index in range(2):
            db.add(Wish(id=f"budget-wish-{index}", user_id=user.id, created_at=now.isoformat(), payload={
                "name": f"Wish {index}",
                "search": {"origins": ["DFW"], "destinations": ["LAS" if index == 0 else "MCO"],
                           "start_date": "2027-01-01", "end_date": "2027-01-01",
                           "trip_type": "one_way", "party": 2, "fare_mode": "mixed"},
                "alerts": {"enabled": True},
            }))
        db.add(RuntimeSetting(key="schedule", value={"interval_seconds": 43200,
            "max_wishes_per_run": 30, "history_days": 30, "audit_days": 90,
            "discovery_enabled": True, "discovery_budget_per_run": 6,
            "discovery_request_units_per_run": 2, "discovery_daily_budget": 2},
            updated_at=now.isoformat()))
        db.commit()

    result = run_once(client.app.state.sessions, now=now, pool=pool)
    assert result["scanned"] == 2
    assert result["discovery_scanned"] == 0
    assert len(pool.calls) == 1
    with client.app.state.sessions() as db:
        usage = db.get(RuntimeSetting, "discovery_usage").value
        assert usage["request_units"] == 2
        assert db.scalar(select(ScanTask).where(ScanTask.last_failure_code == "budget_exhausted"))


def test_email_delivery_is_opt_in_deduplicated_and_testable_without_network(client, monkeypatch, tmp_path):
    password_file = tmp_path / "smtp-pass"
    password_file.write_text("fake-test-only")
    monkeypatch.setenv("NOTIFICATION_EGRESS_ENABLED", "true")
    monkeypatch.setenv("SMTP_HOST", "mail.invalid")
    monkeypatch.setenv("SMTP_FROM", "test@farewander.invalid")
    monkeypatch.setenv("SMTP_PASSWORD_FILE", str(password_file))
    admin = client.put("/api/admin/notifications", headers=admin_headers(), json={
        "discord": False, "email": True, "browser_push": False,
    })
    assert admin.status_code == 200 and admin.json()["ready"]["email"]
    auth = client.post("/api/auth/register", json={"username": "email-user", "password": "safe-test-password-124"})
    csrf = auth.json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    pref = client.put("/api/notification-preferences", headers=headers, json={
        "email_address": "traveler@example.invalid", "email_enabled": True,
        "timezone": "America/Chicago", "quiet_start": 0, "quiet_end": 0,
        "cooldown_minutes": 5,
    })
    assert pref.status_code == 200
    wish = client.post("/api/wishes", headers=headers, json={
        "name": "Email dream", "search": {"destinations": ["LAS"]},
        "alerts": {"enabled": True, "email": True, "timezone": "America/Chicago",
                   "quiet_start": 0, "quiet_end": 0, "minimum_drop_cents": 0},
    })
    assert wish.status_code == 201
    monkeypatch.setenv("NOTIFICATION_EGRESS_ENABLED", "false")
    run_once(client.app.state.sessions)
    with client.app.state.sessions() as db:
        pending = db.scalar(select(DeliveryJob).where(DeliveryJob.channel == "email"))
        assert pending and pending.status == "pending"
        assert "DEMO" in pending.content and "not verified" in pending.content
        job_id = pending.id

    sent = []
    monkeypatch.setenv("NOTIFICATION_EGRESS_ENABLED", "true")
    with client.app.state.sessions() as db:
        count = drain_deliveries(db, datetime.now(UTC),
                                 email_transport=lambda to, subject, body: (sent.append((to, subject, body)) or (True, None)))
        assert count == 1
        assert db.get(DeliveryJob, job_id).status == "delivered"
    assert sent and sent[0][0] == "traveler@example.invalid"
    client.cookies.set("fw_session", auth.cookies.get("fw_session"), path="/api")
    assert client.get("/api/notifications/history").json()["items"]


def test_push_subscription_is_encrypted_and_push_test_uses_fake_delivery(client, monkeypatch, tmp_path):
    key = Fernet.generate_key().decode()
    private_key = tmp_path / "vapid-private"
    private_key.write_text("not-a-live-key-used-by-fake-transport")
    monkeypatch.setenv("NOTIFICATION_ENCRYPTION_KEY", key)
    monkeypatch.setenv("NOTIFICATION_EGRESS_ENABLED", "true")
    monkeypatch.setenv("WEBPUSH_PUBLIC_KEY", "test-public-key")
    monkeypatch.setenv("WEBPUSH_PRIVATE_KEY_FILE", str(private_key))
    assert client.put("/api/admin/notifications", headers=admin_headers(), json={
        "discord": False, "email": False, "browser_push": True,
    }).status_code == 200
    auth = client.post("/api/auth/register", json={"username": "push-user", "password": "safe-test-password-125"})
    headers = {"X-CSRF-Token": auth.json()["csrf_token"]}
    endpoint = "https://fcm.googleapis.com/fcm/send/example-endpoint-token"
    sub = client.post("/api/notifications/push-subscription", headers=headers, json={
        "endpoint": endpoint, "keys": {"p256dh": "abcdefghijk1234567890", "auth": "auth-key-123456789"},
    })
    assert sub.status_code == 201
    assert endpoint not in sub.text
    pref = client.put("/api/notification-preferences", headers=headers, json={
        "email_enabled": False, "push_enabled": True, "timezone": "UTC",
        "quiet_start": 0, "quiet_end": 0,
    })
    assert pref.status_code == 200
    test = client.post("/api/notifications/browser_push/test", headers=headers)
    assert test.status_code == 202
    with client.app.state.sessions() as db:
        stored = db.scalar(select(PushSubscription))
        assert endpoint not in stored.ciphertext
        assert endpoint in Fernet(key.encode()).decrypt(stored.ciphertext.encode()).decode()
        job = db.scalar(select(DeliveryJob).where(DeliveryJob.channel == "browser_push"))
        assert job and job.status == "pending"
        result = drain_deliveries(db, datetime.now(UTC),
                                  push_transport=lambda ciphertext, content: (True, None, False))
        assert result == 1 and db.get(DeliveryJob, job.id).status == "delivered"
    assert client.delete("/api/notifications/push-subscription", headers=headers).status_code == 204
