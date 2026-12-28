from datetime import UTC, datetime
from sqlalchemy import select
from farewander.cache import SearchCache
from farewander.matching import match_trips
from farewander.models import AlertRule, Search, WishInput
from farewander.notifications import enqueue, is_quiet
from farewander.providers import FixtureProvider
from farewander.storage import AlertEvent, User, Wish
from farewander.worker import blocking_redis_client, run_once


def test_worker_blocking_redis_timeout_exceeds_blpop_wait():
    client = blocking_redis_client("redis://localhost:6379/0")
    assert client.connection_pool.connection_kwargs["socket_timeout"] == 35
    assert blocking_redis_client(None) is None


def test_cache_expiry_and_party_keys():
    now = [0]
    cache = SearchCache(ttl=120, clock=lambda: now[0])
    key = cache.key(Search(party=1))
    assert key != cache.key(Search(party=2))
    cache.put(key, {"retrieved_at": "original observation"})
    assert cache.get(key)["retrieved_at"] == "original observation"
    now[0] = 121
    assert cache.get(key) is None
    for i in range(200):
        cache.put(str(i), {})
    assert len(cache.memory) == 128


def test_quiet_hours_dst_and_daytime():
    rule = AlertRule(enabled=True, timezone="America/New_York", quiet_start=22, quiet_end=8)
    assert is_quiet(rule, datetime(2027, 3, 14, 7, 30, tzinfo=UTC))
    assert not is_quiet(rule, datetime(2027, 3, 14, 16, tzinfo=UTC))
    assert is_quiet(rule, datetime(2027, 11, 7, 6, 30, tzinfo=UTC))
    assert not is_quiet(rule.model_copy(update={"quiet_start": 8}), datetime(2027, 11, 7, 6, 30, tzinfo=UTC))


def test_alert_opt_in_dedup_change_threshold_and_worker(client):
    sessions = client.app.state.sessions
    q = Search(destinations=["LAS"])
    trip = match_trips(q, FixtureProvider().search(q))[0]
    now = datetime(2027, 1, 1, 18, tzinfo=UTC)
    with sessions() as db:
        db.add(User(id="u", username="tester", password="unused"))
        db.commit()
        payload = WishInput(name="Vegas", search=q).model_dump(mode="json")
        wish = Wish(id="w", user_id="u", payload=payload)
        db.add(wish)
        db.commit()
        assert not enqueue(db, wish, trip, now)
        wish.payload = {**payload, "alerts": {**payload["alerts"], "enabled": True, "minimum_drop_cents": 500}}
        db.commit()
        assert enqueue(db, wish, trip, now)
        assert not enqueue(db, wish, trip, now)
        assert not enqueue(db, wish, trip.model_copy(update={"total_cents": trip.total_cents - 200}), now)
        assert enqueue(db, wish, trip.model_copy(update={"total_cents": trip.total_cents - 600}), now)
        events = list(db.scalars(select(AlertEvent)))
        assert all(e.payload["demo"] and not e.payload["bookable"] for e in events)
    result = run_once(sessions, now)
    assert result["sent"] == 0 and result["scanned"] == 1
    assert run_once(sessions, now)["queued"] == 0


def test_fallback_cache_has_byte_budget_and_replacement_accounting():
    cache = SearchCache(max_memory_bytes=36)
    cache.put("first", {"value": "123456"})
    cache.put("second", {"value": "1234567"})
    assert cache.get("first") is None
    assert cache.get("second") == {"value": "1234567"}
    cache.put("second", {"value": "a"})
    assert cache.memory_bytes == len(b'{"value":"a"}')
    cache.put("huge", {"value": "x" * 100})
    assert cache.get("huge") is None
