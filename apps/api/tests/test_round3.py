from dataclasses import replace
from datetime import UTC, datetime, timedelta

from cryptography.fernet import Fernet
from sqlalchemy import select

from farewander.cache import SearchCache
from farewander.discord import drain
from farewander.history import history_for, record_observation
from farewander.matching import ranked_trips
from farewander.models import Search
from farewander.provider_pool import Capabilities, ProviderPool, Source
from farewander.providers import FixtureProvider, ProviderFailure
from farewander.storage import DiscordChannel, DiscordJob


def test_provider_failure_isolated_and_scope_shared():
    good = FixtureProvider()

    class Broken:
        name = "broken"

        def search(self, query):
            raise ProviderFailure("access_blocked")

    caps = Capabilities(frozenset({"pass", "paid"}), True, 0, 120, True)
    pool = ProviderPool(SearchCache(), [Source(Broken(), caps), Source(good, caps)])
    query = Search(destinations=["LAS"])
    observations, unavailable = pool.observe(query, demo=True)
    assert unavailable == ["broken"]
    assert observations[0].quotes
    assert not observations[0].cached
    filtered = query.model_copy(update={"fare_mode": "paid", "max_total_cents": 20000})
    observations, _ = pool.observe(filtered, demo=True)
    assert observations[0].cached
    assert pool.health()[0]["consecutive_failures"] == 1
    assert pool.health()[0]["last_failure_code"] == "access_blocked"
    assert "private" not in str(pool.health()).lower()
    assert pool.observe(query, demo=False) == ([], [])


def test_calendar_counts_matches_beyond_page_and_compares_modes(client):
    data = client.post("/api/search", json={
        "destinations": ["LAS", "SRQ"], "start_date": "2027-01-01", "end_date": "2027-01-31",
    }).json()
    assert len(data["trips"]) == 200
    assert sum(day["matches"] for day in data["calendar"]) == data["total_matches"] > 200
    assert data["calendar"][0]["pass_matches"] > 0
    assert {"pass", "paid", "mixed"} <= data["calendar"][0]["prices"].keys()
    assert data["provider_status"][0]["source"] == "fixture"


def test_alternate_return_keeps_transfer_out_of_budget_matches():
    query = Search(destinations=["SRQ"], alternate_returns=True)
    trips, _ = ranked_trips(query, FixtureProvider().search(query))
    alternates = [trip for trip in trips if trip.alternate_return]
    assert alternates and all(trip.inbound.segments[0].origin == "TPA" and trip.stay_hours >= 6
                              for trip in alternates)
    capped = query.model_copy(update={"max_total_cents": 100000})
    trips, _ = ranked_trips(capped, FixtureProvider().search(capped))
    assert trips and not any(trip.alternate_return for trip in trips)


def test_fare_history_dedup_and_availability_evidence(client):
    pool = ProviderPool(SearchCache(), [Source(
        FixtureProvider(), Capabilities(frozenset({"pass", "paid"}), True, 0, 120, True))])
    q = Search(destinations=["LAS"])
    obs = pool.observe(q, demo=True)[0][0]
    quote = obs.quotes[0]
    first = datetime.fromisoformat(obs.fetched_at)

    def sample(i, quotes, complete=True):
        return replace(obs, fetched_at=(first + timedelta(seconds=i)).isoformat(),
                       quotes=quotes, complete=complete)

    with client.app.state.sessions() as db:
        for observation in (sample(0, [quote]), sample(0, [quote]), sample(1, [], False)):
            record_observation(db, q, observation)
        history = history_for(db, q)
        assert len(history["observations"]) == 1
        assert history["observations"][0]["available"]
        assert not history["changes"]
        segment = quote.segments[0].model_copy(update={"base_cents": 101})
        record_observation(db, q, sample(2, [quote.model_copy(update={"segments": [segment]})]))
        record_observation(db, q, sample(3, []))
        history = history_for(db, q)
        assert not history["observations"][0]["available"]
        assert history["observations"][0]["last_seen"] == sample(2, []).fetched_at
        assert [change["available"] for change in history["changes"]] == [False, True]


def test_discord_encryption_explicit_queue_and_at_most_once(client, monkeypatch):
    monkeypatch.setenv("DISCORD_ENCRYPTION_KEY", Fernet.generate_key().decode())
    assert client.get("/api/discord").status_code == 401
    response = client.post("/api/auth/register", json={"username": "discorduser", "password": "test-passphrase-013"})
    headers = {"X-CSRF-Token": response.json()["csrf_token"]}
    address = "https://discord.com/api/webhooks/" + "1" * 18 + "/" + "x" * 50
    assert client.put("/api/discord", json={"webhook": address.replace("discord.com", "discord.com.evil.test")},
                      headers=headers).status_code == 422
    assert client.put("/api/discord", json={"webhook": address}, headers=headers).status_code == 204
    assert address not in client.get("/api/discord").text
    assert client.post("/api/discord/test", headers=headers).status_code == 202
    assert client.post("/api/discord/test", headers=headers).status_code == 429
    delivered = []

    def transport(url, content):
        delivered.append((url, content))
        return True

    with client.app.state.sessions() as db:
        assert address not in db.scalar(select(DiscordChannel)).encrypted_url
        assert drain(db, datetime.now(UTC), transport) == 1
        assert drain(db, datetime.now(UTC), transport) == 0
        assert db.scalar(select(DiscordJob)).state == "delivered"
    assert delivered == [(address, "FareWander TEST · Discord notification test.")]
    assert client.delete("/api/account", headers=headers).status_code == 204
