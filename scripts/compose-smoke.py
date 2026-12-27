"""Exercise a running stack over loopback. Uses throwaway account; deletes it afterward."""
import os
import secrets

import httpx

base = os.getenv("SMOKE_BASE_URL", "http://127.0.0.1:3180")
with httpx.Client(base_url=base, timeout=20) as client:
    assert client.get("/api/ready").status_code == 200
    first = client.post("/api/search", json={"destinations": ["LAS"], "party": 2}).json()
    assert first["demo"] and not first["bookable"]
    assert first["trips"][0]["total_cents"] == 5960
    second = client.post("/api/search", json={"destinations": ["LAS"], "party": 2}).json()
    assert second["cache"] == "hit"
    assert second["cache_backend"] == "redis"
    assert client.get("/api/admin/diagnostics").status_code == 401
    auth = client.post("/api/auth/register", json={"username": f"smoke_{secrets.token_hex(6)}", "password": secrets.token_urlsafe(24)})
    assert auth.status_code == 201, auth.text
    headers = {"X-CSRF-Token": auth.json()["csrf_token"]}
    try:
        wish = client.post("/api/wishes", json={"name": "Integration smoke", "search": {"destinations": ["SRQ"]}}, headers=headers)
        assert wish.status_code == 201
        ident = wish.json()["id"]
        assert any(w["id"] == ident for w in client.get("/api/wishes").json()["wishes"])
        preview = client.get(f"/api/wishes/{ident}/preview").json()
        assert preview["demo"] and preview["delivery"] == "disabled"
        assert client.delete(f"/api/wishes/{ident}", headers=headers).status_code == 204
    finally:
        assert client.delete("/api/account", headers=headers).status_code == 204
print("Compose smoke passed: schema readiness, demo totals, shared Redis cache, accounts, wishes, preview, deletion, admin protection")
