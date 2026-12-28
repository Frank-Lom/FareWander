from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from farewander.frontier_sdk import FrontierFlightsAdapter, classify_failure
from farewander.models import Search
from farewander.providers import ProviderFailure
from farewander.cache import SearchCache
from farewander.provider_pool import Capabilities, ProviderPool, Source
from farewander.runtime_provider import make_provider_pool


class OfflineFrontierClient:
    def __init__(self):
        self.party_sizes = []

    def lowfare_window(self, origin, destination, begin, end):
        return [SimpleNamespace(date=begin.isoformat(), miles_fees=Decimal("5.60"))]

    def flights(self, origin, destination, day, adults=1):
        self.party_sizes.append(adults)
        return [SimpleNamespace(
            depart_time=f"{day}T08:00:00-06:00", arrive_time=f"{day}T10:00:00-08:00",
            flight_number="F9 123", stops=0, currency="USD", standard_fare=Decimal("120.00"),
            discounted_fare=Decimal("85.50"), saver_fare=Decimal("19.00"), miles=15000,
        )]


def test_frontier_sdk_fares_are_normalized_without_bookability_claims():
    client = OfflineFrontierClient()
    adapter = FrontierFlightsAdapter(client, max_operations=2)
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2027, 1, 15),
                   end_date=date(2027, 1, 15), trip_type="one_way", party=2)

    quotes = adapter.search(query)

    assert client.party_sizes == [2]
    assert {(q.fare_mode, q.fare_tier) for q in quotes} == {
        ("paid", "standard"), ("paid", "discounted"), ("pass", "go_wild"), ("award", "award"),
    }
    assert {q.total for q in quotes if q.fare_mode == "paid"} == {12000, 8550}
    assert next(q for q in quotes if q.fare_mode == "pass").total == 1900
    award = next(q for q in quotes if q.fare_mode == "award")
    assert award.miles == 15000 and award.miles_fees_cents == award.total == 560
    assert all(q.confidence == "provider_observed" and q.source == adapter.name for q in quotes)
    assert all(q.capacity == 2 and q.return_status.value == "unknown" for q in quotes)
    assert "Not a booking" in quotes[0].conditions


def test_frontier_local_times_use_known_airport_zones_and_unknown_is_rejected():
    client = OfflineFrontierClient()
    client.flights = lambda origin, destination, day, adults=1: [SimpleNamespace(
        depart_time=f"{day}T08:00:00", arrive_time=f"{day}T10:00:00", flight_number="F9 123",
        stops=0, currency="USD", standard_fare=100, discounted_fare=None, saver_fare=None, miles=None,
    )]
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2027, 1, 15),
                   end_date=date(2027, 1, 15), trip_type="one_way")
    quote = FrontierFlightsAdapter(client).search(query)[0]
    assert quote.segments[0].departure.hour == 14  # 08:00 at DFW -> 14:00 UTC in January.
    assert quote.segments[0].arrival.hour == 18  # 10:00 at LAS -> 18:00 UTC in January.

    unknown = query.model_copy(update={"origins": ["ABC"]})
    with pytest.raises(ProviderFailure) as caught:
        FrontierFlightsAdapter(client).search(unknown)
    assert caught.value.code == "parse_error"


def test_frontier_access_denial_is_classified_and_not_retried_by_adapter():
    class Denied(OfflineFrontierClient):
        def lowfare_window(self, *args):
            raise RuntimeError("HTTP 403: denied with sensitive response body")

    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2027, 1, 15),
                   end_date=date(2027, 1, 15), trip_type="one_way")
    with pytest.raises(ProviderFailure) as caught:
        FrontierFlightsAdapter(Denied()).search(query)
    assert caught.value.code == "access_blocked"
    assert "sensitive" not in str(caught.value)
    assert classify_failure(RuntimeError("HTTP 429" )).code == "rate_limited"
    assert classify_failure(RuntimeError("HTTP 503" )).code == "upstream_server_failure"
    assert classify_failure(RuntimeError("certificate verify failed")).code == "tls_failure"
    assert classify_failure(RuntimeError("Temporary failure in name resolution")).code == "dns_failure"
    assert classify_failure(ImportError("flights missing")).code == "sdk_initialization"


def test_sdk_environment_403_is_masked_by_pinned_sdk(monkeypatch):
    import requests
    import sys
    from types import SimpleNamespace

    class Response:
        status_code = 403
        text = "denied"

    calls = []
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kwargs: (calls.append(url) or Response()))
    class AuthError(Exception):
        pass

    def mocked_get_provider(*args, **kwargs):
        response = requests.Session().get("https://www2.flyfrontier.com/api/environment", timeout=10)
        if response.status_code != 200:
            raise AuthError("BFF_SUBSCRIPTION_KEY unavailable from /api/environment")

    monkeypatch.setitem(sys.modules, "flights", SimpleNamespace(get_provider=mocked_get_provider))
    with pytest.raises(ProviderFailure) as caught:
        FrontierFlightsAdapter().client()
    # The pinned SDK's _load_config discards non-200 status and raises AuthError
    # for the missing key, so status recovery is impossible after process exit.
    assert calls == ["https://www2.flyfrontier.com/api/environment"]
    assert caught.value.code == "authentication"


def test_frontier_search_is_bounded_and_marks_partial_scans():
    query = Search(origins=["DFW"], destinations=["LAS", "SRQ"], start_date=date(2027, 1, 15),
                   end_date=date(2027, 1, 18), trip_type="one_way")
    adapter = FrontierFlightsAdapter(OfflineFrontierClient(), max_operations=1)
    assert adapter.request_budget(query) == 4
    adapter.search(query)
    assert adapter.last_operation_count == 1
    assert adapter.last_partial is True


def test_partial_provider_work_rotates_instead_of_starving_later_routes():
    adapter = FrontierFlightsAdapter(OfflineFrontierClient(), max_operations=2)
    operations = list(range(6))
    first = adapter.selected_operations(operations, cycle=0)
    second = adapter.selected_operations(operations, cycle=1)
    third = adapter.selected_operations(operations, cycle=2)
    assert set(first).isdisjoint(second)
    assert set(first + second + third) == set(operations)


def test_provider_is_opt_in_and_construction_is_network_free(monkeypatch):
    monkeypatch.setenv("FARE_PROVIDER", "frontier_flights_sdk")
    monkeypatch.delenv("FRONTIER_SDK_ACCESS_PERMITTED", raising=False)
    with pytest.raises(RuntimeError, match="explicit operator confirmation"):
        make_provider_pool(SearchCache())
    monkeypatch.setenv("FRONTIER_SDK_ACCESS_PERMITTED", "true")
    pool, provider, demo = make_provider_pool(SearchCache())
    assert not demo and pool.sources[0].adapter is provider
    assert isinstance(provider, FrontierFlightsAdapter) and provider._client is None


def test_live_provider_without_redis_is_budget_denied_before_sdk_initialization():
    adapter = FrontierFlightsAdapter()
    pool = ProviderPool(SearchCache(), [Source(
        adapter, Capabilities(frozenset({"pass", "paid", "award"}), False, 60, 300, False)
    )])
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2027, 1, 15),
                   end_date=date(2027, 1, 15), trip_type="one_way")

    observations, unavailable = pool.observe(query, demo=False)

    assert observations == []
    assert unavailable == [adapter.name]
    assert pool.health()[0]["last_failure_code"] == "budget_exhausted"
    assert adapter._client is None


def test_open_destination_search_uses_sdk_route_discovery_with_a_bound():
    class DiscoveringClient(OfflineFrontierClient):
        def __init__(self):
            super().__init__()
            self.discovered = []

        def destinations(self, origin):
            self.discovered.append(origin)
            return [SimpleNamespace(code="LAS"), SimpleNamespace(code="SRQ")]

    client = DiscoveringClient()
    query = Search(origins=["DFW"], destinations=[], start_date=date(2027, 1, 15),
                   end_date=date(2027, 1, 15), trip_type="one_way")
    quotes = FrontierFlightsAdapter(client).search(query)
    assert client.discovered == ["DFW"]
    assert {quote.segments[0].destination for quote in quotes} == {"LAS", "SRQ"}
