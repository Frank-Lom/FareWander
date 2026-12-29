from datetime import datetime, timezone


def test_user_fare_import_preserves_source_and_cannot_claim_inventory(client):
    registered = client.post("/api/auth/register", json={
        "username": "quoteimporter", "password": "a-long-test-password",
    })
    headers = {"X-CSRF-Token": registered.json()["csrf_token"]}
    payload = {
        "record_kind": "flight", "provider": "Frontier", "origin": "dfw", "destination": "LAS",
        "date": "2027-01-15", "standard_fare": "120.00", "discounted_fare": "85.50",
        "saver_fare": "19.00", "miles": 15000, "miles_fees": "5.60", "currency": "usd",
        "party_size": 2, "price_basis": "per_person", "miles_basis": "per_person",
        "fees_basis": "per_person", "flight_number": "F9 123",
        "depart_time": "2027-01-15T08:00:00-06:00", "arrive_time": "2027-01-15T10:00:00-08:00",
        "observed_at": datetime(2026, 12, 28, tzinfo=timezone.utc).isoformat(),
        "source_note": "User-entered quote from airline checkout",
    }
    preview = client.post("/api/account/fare-observations/preview", json=payload, headers=headers)
    assert preview.status_code == 200
    assert preview.json()["provider_verified"] is False and preview.json()["stored"] is False
    assert client.get("/api/account/fare-observations").json()["observations"] == []
    created = client.post("/api/account/fare-observations", json=payload, headers=headers)
    assert created.status_code == 201
    result = created.json()
    assert result["cash_fares"]["go_wild"]["reported_cents"] == 1900
    assert result["cash_fares"]["standard"]["party_total_cents"] == 24000
    assert result["award"]["party_miles"] == 30000
    assert result["award"]["party_cash_fees_cents"] == 1120
    assert result["source"] == "user_submitted"
    assert result["provider_verified"] is False
    assert result["inventory_confirmed"] is False and result["bookable"] is False
    assert result["observed_at"] == payload["observed_at"]
    duplicate = client.post("/api/account/fare-observations", json=payload, headers=headers)
    assert duplicate.status_code == 201 and duplicate.json()["duplicate"] is True
    assert client.get("/api/account/fare-observations").json()["observations"][0]["source"] == "user_submitted"


def test_user_import_is_private_csrf_protected_and_validated(client):
    first = client.post("/api/auth/register", json={"username": "quoteowner", "password": "a-long-test-password"})
    first_headers = {"X-CSRF-Token": first.json()["csrf_token"]}
    payload = {"record_kind": "day_fare", "provider": "other", "origin": "DFW", "destination": "LAS",
               "date": "2027-01-15", "standard_fare": "99.00"}
    row = client.post("/api/account/fare-observations", json=payload, headers=first_headers).json()
    assert client.post("/api/account/fare-observations", json=payload).status_code == 403
    second = client.post("/api/auth/register", json={"username": "otherowner", "password": "a-long-test-password"})
    second_headers = {"X-CSRF-Token": second.json()["csrf_token"]}
    assert client.get("/api/account/fare-observations").json()["observations"] == []
    assert client.delete(f"/api/account/fare-observations/{row['id']}", headers=second_headers).status_code == 404
    assert client.post("/api/account/fare-observations", json={**payload, "date": "yesterday"},
                       headers=second_headers).status_code == 422
    first_import = client.post("/api/account/fare-observations", json=payload, headers=second_headers)
    repeated_import = client.post("/api/account/fare-observations", json=payload, headers=second_headers)
    assert first_import.json()["observed_at"] is None
    assert repeated_import.json()["duplicate"] is True
