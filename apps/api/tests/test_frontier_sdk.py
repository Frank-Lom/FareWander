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


def mocked_frontier_sdk(monkeypatch, transport):
    import sys
    import types
    import requests

    class AuthError(Exception):
        pass

    class FrontierProvider:
        def __init__(self, **kwargs):
            self.timeout = kwargs["timeout"]
            try:
                response = self._session().get("https://www2.flyfrontier.com/api/environment",
                                               timeout=self.timeout)
            except requests.RequestException as exc:
                raise AuthError("Could not reach Frontier environment") from exc
            self.subscription_key = None
            if response.status_code == 200:
                payload = response.json()
                if isinstance(payload, dict):
                    self.subscription_key = payload.get("BFF_SUBSCRIPTION_KEY")
            if not self.subscription_key:
                raise AuthError("BFF_SUBSCRIPTION_KEY unavailable from /api/environment")

        def _session(self):
            return requests.Session()

    module_names = (
        "flights", "flights.providers", "flights.providers.frontier",
        "flights.providers.frontier.client",
    )
    modules = {name: types.ModuleType(name) for name in module_names}
    modules[module_names[0]].__path__ = []
    modules[module_names[1]].__path__ = []
    modules[module_names[2]].__path__ = []
    modules[module_names[0]].providers = modules[module_names[1]]
    modules[module_names[1]].frontier = modules[module_names[2]]
    modules[module_names[2]].client = modules[module_names[3]]
    modules[module_names[3]].FrontierProvider = FrontierProvider
    modules[module_names[3]].USER_AGENT = "mock-sdk-agent"
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(requests.Session, "request", transport)


def test_sdk_bootstrap_statuses_are_preserved_without_denial_retries(monkeypatch):
    import json
    import requests

    cases = {401: "authentication", 403: "access_blocked", 404: "upstream_error",
             406: "access_blocked", 429: "rate_limited", 503: "upstream_server_failure"}
    for status, code in cases.items():
        calls = []

        def transport(self, method, url, **kwargs):
            calls.append((method, url))
            response = requests.Response()
            response.status_code = status
            response.headers["Retry-After"] = "17" if status == 429 else ""
            response._content = b'{"private":"must not be exposed"}'
            response.url = url
            return response

        mocked_frontier_sdk(monkeypatch, transport)
        with pytest.raises(ProviderFailure) as caught:
            FrontierFlightsAdapter().client()
        assert caught.value.code == code
        assert caught.value.diagnostic["stage"] == "environment_bootstrap"
        assert caught.value.diagnostic["http_status"] == status
        assert caught.value.diagnostic["retry_after"] == ("17" if status == 429 else "")
        assert caught.value.diagnostic["response_bytes"] == len(b'{"private":"must not be exposed"}')
        assert len(calls) == 1
        assert "must not be exposed" not in str(caught.value.diagnostic)

    calls = []
    def valid_transport(self, method, url, **kwargs):
        calls.append(url)
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps({"BFF_SUBSCRIPTION_KEY": "mock-only"}).encode()
        response.url = url
        return response
    mocked_frontier_sdk(monkeypatch, valid_transport)
    adapter = FrontierFlightsAdapter()
    adapter.client()
    assert adapter.last_diagnostic == {
        "stage": "environment_bootstrap", "http_status": 200, "retry_after": None,
        "content_type": None, "response_bytes": len(b'{"BFF_SUBSCRIPTION_KEY": "mock-only"}'),
        "missing_fields": [], "failure_code": None,
    }


def test_sdk_bootstrap_formats_missing_fields_and_network_failures_are_safe(monkeypatch):
    import requests

    def response_transport(body):
        def transport(self, method, url, **kwargs):
            response = requests.Response()
            response.status_code = 200
            response._content = body
            response.url = url
            return response
        return transport

    mocked_frontier_sdk(monkeypatch, response_transport(b"not-json"))
    with pytest.raises(ProviderFailure) as caught:
        FrontierFlightsAdapter().client()
    assert caught.value.code == "parse_error"
    assert caught.value.diagnostic["http_status"] == 200

    mocked_frontier_sdk(monkeypatch, response_transport(b"[]"))
    with pytest.raises(ProviderFailure) as caught:
        FrontierFlightsAdapter().client()
    assert caught.value.code == "response_schema_failure"
    assert caught.value.diagnostic["missing_fields"] == ["root_object"]

    mocked_frontier_sdk(monkeypatch, response_transport(b"{}"))
    with pytest.raises(ProviderFailure) as caught:
        FrontierFlightsAdapter().client()
    assert caught.value.code == "configuration_missing"
    assert caught.value.diagnostic["missing_fields"] == ["BFF_SUBSCRIPTION_KEY"]

    errors = [
        (requests.exceptions.ConnectionError("NameResolutionError: temporary failure in name resolution"), "dns_failure"),
        (requests.exceptions.ConnectionError("connection refused"), "network_error"),
        (requests.exceptions.Timeout("connect timed out"), "timeout"),
        (requests.exceptions.SSLError("certificate verify failed"), "tls_failure"),
    ]
    for error, expected in errors:
        def failing_transport(self, method, url, **kwargs):
            raise error
        mocked_frontier_sdk(monkeypatch, failing_transport)
        with pytest.raises(ProviderFailure) as caught:
            FrontierFlightsAdapter().client()
        assert caught.value.code == expected
        assert caught.value.diagnostic["stage"] == "environment_bootstrap"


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
