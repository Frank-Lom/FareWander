from sqlalchemy import select
from farewander.storage import ObservedRoute, User
from farewander.security import token_hash


def register(client, username="traveler"):
    response = client.post("/api/auth/register", json={"username": username, "password": "a-long-test-password"})
    assert response.status_code == 201
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def test_health_openapi_and_demo_search(client):
    assert client.get("/api/health").json()["live_enabled"] is False
    assert client.get("/api/ready").status_code == 200
    assert client.get("/api/openapi.json").json()["openapi"]
    response = client.post("/api/search", json={"destinations": ["LAS"]})
    assert response.status_code == 200
    data = response.json()
    assert data["demo"] and not data["bookable"]
    assert data["trips"][0]["booking_url"] is None
    assert client.post("/api/search", json={"destinations": ["LAS"]}).json()["cache"] == "hit"
    assert client.post("/api/search", json={"party": 20}).status_code == 422


def test_auth_csrf_wishes_private_and_delete(client):
    assert client.get("/api/wishes").status_code == 401
    headers = register(client)
    with client.app.state.sessions() as db:
        user = db.scalar(select(User))
        assert user.password.startswith("scrypt$")
        assert user.role == "user"
    cookie = client.cookies.get("fw_session")
    assert token_hash(cookie) != cookie
    assert client.post("/api/wishes", json={"name": "Vegas", "search": {}}).status_code == 403
    payload = {"name": "Vegas", "search": {"destinations": ["LAS"]}}
    result = client.post("/api/wishes", json=payload, headers=headers)
    assert result.status_code == 201
    wish_id = result.json()["id"]
    assert len(client.get("/api/wishes").json()["wishes"]) == 1
    preview = client.get(f"/api/wishes/{wish_id}/preview").json()
    assert preview["delivery"] == "disabled" and preview["alerts"][0]["demo"]
    assert client.put(f"/api/wishes/{wish_id}", json={**payload, "name": "Renamed"}, headers=headers).status_code == 200
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    second = register(client, "someone_else")
    assert client.get(f"/api/wishes/{wish_id}").status_code == 404
    assert client.get(f"/api/wishes/{wish_id}/preview").status_code == 404
    assert client.delete(f"/api/wishes/{wish_id}", headers=second).status_code == 404
    assert client.get("/api/wishes").json()["wishes"] == []
    assert client.delete("/api/account", headers=second).status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    login = client.post("/api/auth/login", json={"username": "traveler", "password": "a-long-test-password"})
    assert login.status_code == 200
    headers = {"X-CSRF-Token": login.json()["csrf_token"]}
    assert client.delete(f"/api/wishes/{wish_id}", headers=headers).status_code == 204


def test_account_airport_preferences_are_private_and_validated(client):
    assert client.get("/api/account/preferences").status_code == 401
    headers = register(client)
    assert client.get("/api/account/preferences").json() == {
        "home_origin": None, "nearby_origins": [], "favorite_destinations": [],
        "party_size": 2, "gowild_pass": False,
    }
    saved = client.put("/api/account/preferences", headers=headers, json={
        "home_origin": "DFW", "nearby_origins": ["DEN", "DAL"],
        "favorite_destinations": ["LAS", "DTW", "SRQ", "MCO", "JFK", "LGA", "EWR"],
    })
    assert saved.status_code == 200
    assert client.get("/api/account/preferences").json()["nearby_origins"] == ["DEN", "DAL"]
    assert client.put("/api/account/preferences", headers=headers, json={
        "home_origin": "DFW", "nearby_origins": ["DFW"],
    }).status_code == 422
    assert client.put("/api/account/preferences", json={"home_origin": "BAD"}).status_code == 403


def test_admin_disabled_or_authenticated(client, monkeypatch):
    assert client.get("/api/admin/diagnostics").status_code == 401
    good = {"Authorization": "Bearer test-admin-" + "a" * 32}
    data = client.get("/api/admin/diagnostics", headers=good).json()
    assert data["provider"]["live_enabled"] is False
    monkeypatch.delenv("ADMIN_TOKEN")
    assert client.get("/api/admin/diagnostics", headers=good).status_code == 401


def test_protected_initial_admin_bootstrap_forces_password_change_and_session_csrf(client):
    admin = {"Authorization": "Bearer test-admin-" + "a" * 32}
    assert client.post("/api/admin/bootstrap").status_code == 401
    created = client.post("/api/admin/bootstrap", headers=admin)
    assert created.status_code == 201
    assert created.json()["must_change_password"] is True
    with client.app.state.sessions() as db:
        user = db.scalar(select(User).where(User.username == "admin"))
        assert user.role == "admin" and user.must_change_password
        assert user.password.startswith("scrypt$")
    assert client.post("/api/auth/login", json={"username": "admin", "password": "admin"}).status_code == 403
    assert client.cookies.get("fw_session") is None
    assert client.post("/api/admin/bootstrap", headers=admin).status_code == 409
    assert client.post("/api/admin/bootstrap/password", json={"new_password": "long-enough-admin-password"}).status_code == 401
    changed = client.post("/api/admin/bootstrap/password", headers=admin,
                          json={"new_password": "new-secure-admin-password-291"})
    assert changed.status_code == 200 and changed.json()["must_change_password"] is False
    assert client.post("/api/admin/bootstrap/password", headers=admin,
                       json={"new_password": "another-secure-admin-password-292"}).status_code == 409
    assert client.post("/api/auth/login", json={"username": "admin", "password": "admin"}).status_code == 401
    login = client.post("/api/auth/login", json={
        "username": "admin", "password": "new-secure-admin-password-291",
    })
    assert login.status_code == 200
    assert client.get("/api/admin/dashboard").status_code == 200
    assert client.post("/api/admin/scans").status_code == 403
    assert client.post("/api/admin/scans", headers={"X-CSRF-Token": login.json()["csrf_token"]}).status_code == 202


def test_admin_runtime_limits_user_search_and_password_reset(client):
    admin = {"Authorization": "Bearer test-admin-" + "a" * 32}
    created = client.post("/api/admin/bootstrap", headers=admin)
    assert created.status_code == 201
    assert client.post("/api/admin/bootstrap/password", headers=admin,
                       json={"new_password": "initial-secure-owner-password"}).status_code == 200
    account = client.post("/api/auth/register", json={
        "username": "searchable_account", "password": "original-secure-user-password",
    })
    assert account.status_code == 201
    with client.app.state.sessions() as db:
        user = db.scalar(select(User).where(User.username == "searchable_account"))
        user_id = user.id
    result = client.get("/api/admin/dashboard?q=searchable", headers=admin).json()
    assert [row["username"] for row in result["users"]] == ["searchable_account"]
    reset = client.put(f"/api/admin/users/{user_id}/password", headers=admin,
                       json={"new_password": "replacement-secure-user-password"})
    assert reset.status_code == 200 and "password" not in reset.json()
    assert client.post("/api/auth/login", json={"username": "searchable_account",
                                                "password": "original-secure-user-password"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "searchable_account",
                                                "password": "replacement-secure-user-password"}).status_code == 200
    assert client.patch(f"/api/admin/users/{user_id}", headers=admin,
                        json={"active": False}).status_code == 200
    assert client.patch(f"/api/admin/users/{user_id}", headers=admin,
                        json={"active": True}).status_code == 200
    settings = {"registration_enabled": False, "max_party_size": 3, "max_origins": 2,
                "max_destinations": 4, "max_search_days": 30, "notification_limit_per_hour": 5,
                "provider_enabled": False}
    assert client.put("/api/admin/application-settings", headers=admin, json=settings).status_code == 200
    assert client.get("/api/admin/dashboard", headers=admin).json()["application_settings"]["provider_enabled"] is False
    assert client.post("/api/auth/register", json={"username": "blocked_signup",
                                                   "password": "blocked-secure-password"}).status_code == 403
    assert client.post("/api/search", json={"origins": ["DFW"], "destinations": ["LAS"],
                                             "party": 2}).status_code == 503
    assert client.post("/api/search", json={"origins": ["DFW"], "destinations": ["LAS"],
                                             "party": 4}).status_code == 422
    owner = client.get("/api/admin/dashboard?q=admin", headers=admin).json()["users"]
    assert owner and owner[0]["username"] == "admin"
    owner_id = owner[0]["id"]
    assert client.patch(f"/api/admin/users/{owner_id}", headers=admin,
                        json={"role": "user"}).status_code == 409


def test_discord_webhooks_are_multiple_private_and_never_return_secrets(client, monkeypatch):
    from cryptography.fernet import Fernet

    monkeypatch.setenv("DISCORD_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("NOTIFICATION_EGRESS_ENABLED", "true")
    user_headers = register(client, "discord_owner")
    url = "https://discord.com/api/webhooks/1234567890123456/" + "a" * 32
    first = client.post("/api/discord/webhooks", headers=user_headers, json={
        "name": "Trips", "webhook": url, "cooldown_minutes": 20,
    })
    second = client.post("/api/discord/webhooks", headers=user_headers, json={
        "name": "Price alerts", "webhook": url, "cooldown_minutes": 45,
    })
    assert first.status_code == second.status_code == 201
    assert url not in first.text and url not in second.text
    status = client.get("/api/discord").json()
    assert [item["name"] for item in status["webhooks"]] == ["Price alerts", "Trips"]
    client.post("/api/auth/logout", headers=user_headers)
    other_headers = register(client, "other_discord_user")
    assert client.patch(f"/api/discord/webhooks/{first.json()['id']}", headers=other_headers,
                        json={"enabled": False}).status_code == 404
    assert client.delete(f"/api/discord/webhooks/{second.json()['id']}",
                         headers=other_headers).status_code == 404


def test_observed_route_catalog_is_explicitly_incomplete_and_admin_controllable(client):
    with client.app.state.sessions() as db:
        db.add(ObservedRoute(id="route-test", source="frontier_http_unofficial", origin="DFW",
                             destination="LAS", first_seen="2026-12-01T00:00:00+00:00",
                             last_seen="2026-12-29T00:00:00+00:00", observations=2, enabled=True))
        db.commit()
    catalog = client.get("/api/routes?origin=DFW").json()
    assert catalog["complete"] is False
    assert catalog["routes"][0]["origin"] == "DFW"
    assert catalog["routes"][0]["destination"] == "LAS"
    assert client.post("/api/search", json={"origins": ["DFW"], "destinations": []}).status_code == 200
    admin = {"Authorization": "Bearer test-admin-" + "a" * 32}
    assert client.patch("/api/admin/routes/route-test", headers=admin,
                        json={"enabled": False}).status_code == 200
    assert client.get("/api/routes?origin=DFW").json()["routes"] == []


def test_operator_route_candidates_are_private_admin_input_and_not_confirmed_inventory(client):
    assert client.post("/api/admin/route-candidates", json={"routes": ["DFW-LAS"]}).status_code == 401
    admin = {"Authorization": "Bearer test-admin-" + "a" * 32}
    imported = client.post("/api/admin/route-candidates", headers=admin,
                           json={"routes": ["dfw-las", "DFW-MCO", "DFW-LAS"]})
    assert imported.status_code == 200 and imported.json()["accepted"] == 2
    routes = client.get("/api/routes?origin=DFW").json()
    assert routes["complete"] is False
    assert {route["route_kind"] for route in routes["routes"]} == {"candidate"}
    assert all(route["fresh"] is False for route in routes["routes"])
    result = client.post("/api/search", json={"origins": ["DFW"], "destinations": []})
    assert result.status_code == 200 and result.json()["demo"] is True
    assert result.json()["provider_status"][0]["source"] == "fixture"


def test_same_origin_browser_search_passes_public_origin_check(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://farewander.net")
    result = client.post("/api/search", headers={"Origin": "https://farewander.net"}, json={
        "origins": ["DFW"], "destinations": ["LAS"], "trip_type": "one_way",
    })
    assert result.status_code == 200
    rejected = client.post("/api/search", headers={"Origin": "https://other.invalid"}, json={
        "origins": ["DFW"], "destinations": ["LAS"], "trip_type": "one_way",
    })
    assert rejected.status_code == 403
    assert rejected.json()["detail"] == "Origin not allowed"
    assert rejected.headers["x-request-id"]


def test_security_headers_origin_and_size(client):
    assert client.post("/api/search", json={}, headers={"Origin": "https://evil.invalid"}).status_code == 403
    assert client.post("/api/search", content=b"x" * 65537).status_code == 413
    assert client.get("/api/health").headers["x-content-type-options"] == "nosniff"
    assert client.post("/api/auth/register", json={"username": "tester", "password": "short"}).status_code == 422


def test_rate_limit(client):
    for _ in range(120):
        assert client.get("/api/health").status_code == 200
    limited = client.get("/api/health")
    assert limited.status_code == 429 and limited.headers["retry-after"] == "60"


def test_provider_error_isolation(client):
    def fail(query):
        raise RuntimeError("sensitive-provider-error")
    client.app.state.provider.search = fail
    result = client.post("/api/search", json={})
    assert result.status_code == 503 and "sensitive" not in result.text
    assert client.get("/api/health").status_code == 200


def test_unknown_provider_fails_closed(monkeypatch):
    import pytest
    from farewander.main import create_app
    monkeypatch.setenv("FARE_PROVIDER", "live")
    with pytest.raises(RuntimeError):
        create_app()
