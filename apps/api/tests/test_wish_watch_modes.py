from sqlalchemy import func, select

from farewander.storage import Wish


def test_duplicate_wish_request_returns_existing_record_without_creating_another(client):
    auth = client.post("/api/auth/register", json={"username": "watch-user",
                                                    "password": "test-passphrase-for-watches-34"})
    headers = {"X-CSRF-Token": auth.json()["csrf_token"]}
    body = {"name": "Rolling escape", "watch_mode": "rolling", "rolling_days": 10,
            "search": {"origins": ["DFW"], "destinations": ["LAS"], "start_date": "2027-02-01",
                       "end_date": "2027-02-02", "return_end_date": "2027-02-06", "party": 2},
            "alerts": {"enabled": True}}
    first = client.post("/api/wishes", headers=headers, json=body)
    second = client.post("/api/wishes", headers=headers, json=body)
    assert first.status_code == second.status_code == 201
    assert not first.json()["duplicate"]
    assert second.json()["duplicate"]
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["watch_mode"] == "rolling"
    with client.app.state.sessions() as db:
        assert db.scalar(select(func.count(Wish.id))) == 1
