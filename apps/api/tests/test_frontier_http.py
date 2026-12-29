from datetime import UTC, date, datetime
from io import BytesIO
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import pytest

from farewander.frontier_http import (FrontierHTTPAdapter, FrontierRedirectHandler,
                                      normalize_flights, parse_flightdata)
from farewander.models import Search, ZONES
from farewander.providers import ProviderFailure
from farewander.cache import SearchCache
from farewander.provider_pool import Capabilities, ProviderPool, Source
from farewander.runtime_provider import make_provider_pool
from farewander.matching import ranked_trips
from time import monotonic


def page(flights):
    import json

    payload = {"journeys": [{"isReturnTrip": False, "flights": flights}]}
    return f"<script>FlightData = '{json.dumps(payload)}';</script>".encode()


def flight(*, origin="DFW", destination="LAS", day="2026-12-29", seats="3 Seats Left!"):
    return {
        "stopCount": 1,
        "standardFare": 120.00,
        "discountDenFare": 85.50,
        "isGoWildFareEnabled": True,
        "goWildFare": 18.75,
        "goWildFareSeatsRemaining": seats,
        "milesFare": 15000,
        "milesFees": 5.60,
        "legs": [
            {"departureStation": origin, "arrivalStation": "DEN", "flightNumber": "123",
             "carrierCode": "F9", "departureDate": f"{day}T08:00:00-06:00",
             "departureDateFormatted": "human-readable date ignored",
             "arrivalDate": f"{day}T09:00:00-07:00"},
            {"departureStation": "DEN", "arrivalStation": destination, "flightNumber": "456",
             "carrierCode": "F9", "departureDate": f"{day}T10:15:00-07:00",
             "arrivalDate": f"{day}T11:45:00-08:00"},
        ],
    }


class Response:
    def __init__(self, body, status=200, headers=None):
        self.status = status
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}
        self.body = body

    def read(self, size=-1):
        return self.body if size < 0 else self.body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class Opener:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def open(self, request, timeout):
        self.calls.append((request, timeout))
        if isinstance(self.response, Exception):
            raise self.response
        if self.response.status >= 400:
            raise HTTPError(request.full_url, self.response.status, "upstream error",
                            self.response.headers, BytesIO(self.response.body))
        return self.response


class DistributedLock:
    def __init__(self, acquired=True):
        self.acquired = acquired
        self.released = False

    def acquire(self, **_kwargs):
        return self.acquired

    def release(self):
        self.released = True


class LockRedis:
    def __init__(self, lock):
        self.lock_object = lock
        self.requested = None

    def lock(self, name, timeout):
        self.requested = (name, timeout)
        return self.lock_object


class BudgetRedis:
    def __init__(self):
        self.values = {}

    def pipeline(self):
        self.commands = []
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def incrby(self, key, amount):
        self.commands.append(("incr", key, amount))
        return self

    def expire(self, key, _seconds):
        self.commands.append(("expire", key, 0))
        return self

    def execute(self):
        result = []
        for operation, key, amount in self.commands:
            if operation == "incr":
                self.values[key] = self.values.get(key, 0) + amount
                result.append(self.values[key])
            else:
                result.append(True)
        return result

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, **_kwargs):
        self.values[key] = value
        return True

    def delete(self, key):
        self.values.pop(key, None)
        return True

    def setex(self, _key, _ttl, _value):
        return True


def test_frontier_http_preserves_fare_tiers_segments_party_and_provenance():
    opener = Opener(Response(page([flight()])))
    adapter = FrontierHTTPAdapter(max_operations=1, opener_factory=lambda: opener)
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2026, 12, 29),
                   end_date=date(2026, 12, 29), trip_type="one_way", party=2)

    quotes = adapter.search(query)

    assert len(opener.calls) == adapter.last_operation_count == 1
    request, timeout = opener.calls[0]
    params = parse_qs(urlsplit(request.full_url).query)
    assert request.method == "GET" and params["ADT"] == ["2"] and timeout == 20
    assert request.get_header("User-agent").startswith("FareWander/")
    assert {quote.fare_tier for quote in quotes} == {"standard", "discounted", "go_wild", "award"}
    paid = next(quote for quote in quotes if quote.fare_tier == "standard")
    assert paid.reported_total_cents == paid.total == 12000
    assert paid.price_basis == "per_person" and paid.capacity == 2
    assert paid.segments[0].flight_number == "F9 123"
    assert paid.segments[0].operating_carrier == "F9"
    assert len(paid.segments) == 2 and paid.stops == 1
    assert paid.segments[0].departure == datetime(2026, 12, 29, 14, tzinfo=UTC)
    assert paid.segments[1].arrival == datetime(2026, 12, 29, 19, 45, tzinfo=UTC)
    assert paid.segments[0].taxes_cents is None and paid.segments[0].mandatory_fees_cents is None
    gowild = next(quote for quote in quotes if quote.fare_tier == "go_wild")
    assert gowild.reported_total_cents == gowild.total == 1875 and gowild.capacity == 3
    assert gowild.inventory_status == "reported_sufficient" and gowild.remaining_seats == 3
    assert paid.booking_url.startswith("https://booking.flyfrontier.com/Flight/InternalSelect?")
    assert parse_qs(urlsplit(paid.booking_url).query)["ADT"] == ["2"]
    award = next(quote for quote in quotes if quote.fare_mode == "award")
    assert award.miles == 15000 and award.miles_fees_cents == 560
    assert all(quote.source == adapter.name and quote.confidence == "provider_observed" for quote in quotes)
    assert all("not endorsed by Frontier" in quote.conditions for quote in quotes)
    calendar = {date(2026, 12, 29): {"matches": 0, "complete": 0, "pass_matches": 0,
                                    "prices": {}, "award_miles": {}}}
    trips, count = ranked_trips(query, quotes, calendar=calendar)
    assert count == 3
    assert any(trip.fare_mode == "pass" and trip.total_cents == 3750 for trip in trips)
    assert calendar[date(2026, 12, 29)]["pass_matches"] == 1
    assert calendar[date(2026, 12, 29)]["prices"]["pass"] == 3750


def test_http_adapter_does_not_claim_gowild_for_insufficient_seat_count():
    quotes = normalize_flights([flight(seats="1 Seat Left!")], "DFW", "LAS", 2,
                               datetime.now(UTC))
    assert "go_wild" not in {quote.fare_tier for quote in quotes}


def test_http_adapter_preserves_party_specific_gowild_offer_with_unknown_remaining_seats():
    quotes = normalize_flights([flight(seats=None)], "DFW", "LAS", 2, datetime.now(UTC))
    gowild = next(quote for quote in quotes if quote.fare_tier == "go_wild")
    assert gowild.capacity == 2
    assert gowild.remaining_seats is None and gowild.inventory_status == "unknown"
    assert "exact remaining GoWild seats may be undisclosed" in gowild.conditions


def test_http_adapter_parses_frontier_formatted_local_times_when_iso_fields_are_absent():
    row = flight()
    for index, leg in enumerate(row["legs"]):
        leg["departureDateFormatted"] = ("12/29/2026 08:00 AM" if index == 0
                                          else "12/29/2026 10:15 AM")
        leg["arrivalDateFormatted"] = ("12/29/2026 09:00 AM" if index == 0
                                       else "12/29/2026 11:45 AM")
        del leg["departureDate"]
        del leg["arrivalDate"]
    quotes = normalize_flights([row], "DFW", "LAS", 2, datetime.now(UTC))
    assert quotes[0].segments[0].departure == datetime(2026, 12, 29, 14, tzinfo=UTC)
    assert quotes[0].segments[0].arrival == datetime(2026, 12, 29, 16, tzinfo=UTC)


def test_http_adapter_normalizes_nationwide_candidate_airport_timezones():
    assert ZONES["SEA"] == "America/Los_Angeles"
    quotes = normalize_flights([flight(destination="SEA", day="2026-12-30")], "DFW", "SEA", 2,
                               datetime.now(UTC), travel_date=date(2026, 12, 30))
    assert quotes
    assert quotes[0].segments[-1].destination == "SEA"
    assert quotes[0].segments[-1].arrival == datetime(2026, 12, 30, 19, 45, tzinfo=UTC)


def test_sanitized_live_response_normalizes_real_frontier_schema_into_search_calendar_and_matcher():
    fixture = Path(__file__).parent / "fixtures/frontier_live_20261228_sanitized.json"
    sample = json.loads(fixture.read_text())
    observed_at = datetime(2026, 12, 28, 5, 12, tzinfo=UTC)
    partial = []
    quotes = normalize_flights(sample["flights"], "DFW", "LAS", 2, observed_at,
                              travel_date=date.fromisoformat(sample["travel_date"]),
                              partial_errors=partial)

    assert partial == []
    assert len(quotes) == 6
    assert {quote.fare_tier for quote in quotes} == {"standard", "discounted"}
    assert quotes[0].observed_at == observed_at
    assert quotes[0].source == "frontier_http_unofficial"
    assert quotes[0].segments[0].flight_number == "F9 1649"
    assert quotes[0].segments[0].operating_carrier == "F9"
    assert quotes[0].reported_total_cents == 18798
    assert quotes[0].price_basis == "per_person"
    assert quotes[0].segments[0].taxes_cents is None
    assert quotes[0].segments[0].mandatory_fees_cents is None
    connection = next(quote for quote in quotes if quote.id.endswith("F9 3283+F9 1019-standard"))
    assert connection.stops == 1 and len(connection.segments) == 2
    assert connection.segments[0].arrival == datetime(2026, 12, 28, 13, 52, tzinfo=UTC)
    assert connection.segments[1].departure == datetime(2026, 12, 28, 15, 23, tzinfo=UTC)
    assert connection.segments[-1].arrival == datetime(2026, 12, 28, 16, 37, tzinfo=UTC)

    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2026, 12, 28),
                   end_date=date(2026, 12, 28), trip_type="one_way", party=2,
                   fare_mode="paid")
    calendar = {date(2026, 12, 28): {"matches": 0, "complete": 0, "pass_matches": 0,
                                    "prices": {}, "award_miles": {}}}
    trips, count = ranked_trips(query, quotes, calendar=calendar)
    assert count == 6 and trips
    assert calendar[date(2026, 12, 28)]["complete"] == 6
    assert all(trip.total_cents is not None for trip in trips)
    assert calendar[date(2026, 12, 28)]["prices"]["paid"] == min(
        trip.total_cents for trip in trips if trip.total_cents is not None)


def test_live_party_comparison_supports_per_person_pricing_and_undisclosed_gowild_seats():
    path = Path(__file__).parent / "fixtures/frontier_live_den_las_party_compare_20261228.json"
    pair = json.loads(path.read_text())
    normalized = []
    for party_name in ("party_1", "party_2"):
        observed = pair[party_name]
        row = {key: value for key, value in observed.items()
               if key not in {"adults", "flightNumber", "carrierCode", "departureStation", "arrivalStation",
                              "departureDate", "arrivalDate"}}
        row["legs"] = [{"departureStation": observed["departureStation"],
                        "arrivalStation": observed["arrivalStation"],
                        "flightNumber": observed["flightNumber"],
                        "carrierCode": observed["carrierCode"],
                        "departureDate": observed["departureDate"],
                        "arrivalDate": observed["arrivalDate"]}]
        quotes = normalize_flights([row], "DEN", "LAS", observed["adults"],
                                   datetime(2026, 12, 28, 5, 30, tzinfo=UTC),
                                   travel_date=date(2026, 12, 28))
        normalized.extend(quotes)

    standard = [quote for quote in normalized if quote.fare_tier == "standard"]
    discounted = [quote for quote in normalized if quote.fare_tier == "discounted"]
    gowild = [quote for quote in normalized if quote.fare_tier == "go_wild"]
    assert [quote.reported_total_cents for quote in standard] == [26098, 26098]
    assert [quote.reported_total_cents for quote in discounted] == [25998, 25998]
    assert [quote.reported_total_cents for quote in gowild] == [17899, 17899]
    assert all(quote.price_basis == "per_person" for quote in normalized)
    assert [quote.capacity for quote in gowild] == [1, 2]
    assert all("exact remaining GoWild seats may be undisclosed" in quote.conditions for quote in gowild)
    assert all(quote.miles is None for quote in normalized)


def test_time_only_fields_support_overnights_connections_and_duration_fallback():
    overnight = {
        "legs": [
            {"departureStation": "DFW", "arrivalStation": "LAS", "flightNumber": "99",
             "carrierCode": "F9", "departureTime": "11:50 PM", "arrivalTime": "12:30 AM",
             "duration": "02:40:00"},
        ],
        "standardFare": 100,
    }
    quotes = normalize_flights([overnight], "DFW", "LAS", 1,
                               datetime(2026, 12, 28, tzinfo=UTC), travel_date=date(2026, 12, 28))
    segment = quotes[0].segments[0]
    assert segment.departure == datetime(2026, 12, 29, 5, 50, tzinfo=UTC)
    assert segment.arrival == datetime(2026, 12, 29, 8, 30, tzinfo=UTC)

    connection = {
        "legs": [
            {"departureStation": "DFW", "arrivalStation": "DEN", "flightNumber": 1,
             "carrierCode": "F9", "departureTime": "10:00 PM", "arrivalTime": "11:00 PM"},
            {"departureStation": "DEN", "arrivalStation": "LAS", "flightNumber": 2,
             "carrierCode": "F9", "departureTime": "12:15 AM", "arrivalTime": "1:00 AM"},
        ],
        "standardFare": 100,
    }
    quotes = normalize_flights([connection], "DFW", "LAS", 1,
                               datetime(2026, 12, 28, tzinfo=UTC), travel_date=date(2026, 12, 28))
    assert quotes[0].segments[0].arrival == datetime(2026, 12, 29, 6, 0, tzinfo=UTC)
    assert quotes[0].segments[1].departure == datetime(2026, 12, 29, 7, 15, tzinfo=UTC)

    duration_only = {"legs": [{"departureStation": "DFW", "arrivalStation": "LAS",
                               "flightNumber": 3, "carrierCode": "F9",
                               "departureTime": "8:00 AM", "duration": "3 hrs 5 min"}],
                     "standardFare": 100}
    quotes = normalize_flights([duration_only], "DFW", "LAS", 1,
                               datetime(2026, 12, 28, tzinfo=UTC), travel_date=date(2026, 12, 28))
    assert quotes[0].segments[0].arrival == datetime(2026, 12, 28, 17, 5, tzinfo=UTC)
    assert "calculated from listed leg durations" in quotes[0].conditions


def test_station_code_whitespace_does_not_drop_known_airport_timezones():
    observed = flight(origin=" DFW ", destination=" SEA ")
    observed["legs"][0]["departureStation"] = " DFW "
    observed["legs"][0]["arrivalStation"] = " DEN "
    observed["legs"][1]["departureStation"] = " DEN "
    observed["legs"][1]["arrivalStation"] = " SEA "
    quotes = normalize_flights([observed], "DFW", "SEA", 1,
                               datetime.now(UTC), travel_date=date(2026, 12, 29))
    assert len(quotes) == 4
    assert quotes[0].segments[0].origin == "DFW"
    assert quotes[0].segments[-1].destination == "SEA"


def test_malformed_individual_itinerary_is_skipped_with_partial_coverage_preserved():
    valid = flight()
    invalid = flight()
    invalid["legs"][0]["arrivalDate"] = "not a timestamp"
    invalid["legs"][0]["arrivalDateFormatted"] = "not a time"
    errors = []
    quotes = normalize_flights([invalid, valid], "DFW", "LAS", 1,
                               datetime.now(UTC), travel_date=date(2026, 12, 29),
                               partial_errors=errors)
    assert quotes
    assert len(quotes) == 4
    assert errors == ["leg.arrivalDate/formatted-time"]

    adapter = FrontierHTTPAdapter(max_operations=1,
                                  opener_factory=lambda: Opener(Response(page([invalid, valid]))))
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2026, 12, 29),
                   end_date=date(2026, 12, 29), trip_type="one_way")
    accepted = adapter.search(query)
    assert len(accepted) == 4
    assert adapter.health()["last_partial"] is True
    assert adapter.health()["last_diagnostic"]["partial_coverage"] is True
    assert adapter.health()["last_diagnostic"]["malformed_itineraries"] == 1


@pytest.mark.parametrize(("status", "code"), [
    (401, "authentication"), (403, "access_blocked"), (406, "access_blocked"),
    (429, "rate_limited"), (404, "upstream_error"), (503, "upstream_server_failure"),
])
def test_http_statuses_keep_sanitized_diagnostics_and_never_retry(status, code):
    opener = Opener(Response(b"private response body", status=status,
                             headers={"Retry-After": "71", "Content-Type": "text/plain"}))
    adapter = FrontierHTTPAdapter(max_operations=1, opener_factory=lambda: opener)
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2026, 12, 29),
                   end_date=date(2026, 12, 29), trip_type="one_way")

    with pytest.raises(ProviderFailure) as caught:
        adapter.search(query)

    assert caught.value.code == code
    assert caught.value.diagnostic["http_status"] == status
    assert caught.value.diagnostic["retry_after"] == "71"
    assert caught.value.diagnostic["response_bytes"] == 0
    assert "private response body" not in str(caught.value)
    assert len(opener.calls) == 1


def test_http_adapter_separates_empty_inventory_from_malformed_or_challenge_responses():
    assert parse_flightdata(b"<script>FlightData = '{\"journeys\":[]}';</script>") == []
    assert parse_flightdata(b"<script>FlightData = '{\"journeys\":[{\"flights\":null}]}';</script>") == []
    with pytest.raises(ProviderFailure) as malformed:
        parse_flightdata(b"<script>FlightData = '{not-json}';</script>")
    assert malformed.value.code == "parse_error"
    with pytest.raises(ProviderFailure) as missing:
        parse_flightdata(b"<html>no embedded result</html>")
    assert missing.value.code == "response_schema_failure"
    with pytest.raises(ProviderFailure) as challenge:
        parse_flightdata(b"<html>Verify you are human</html>")
    assert challenge.value.code == "access_blocked"


def test_http_adapter_classifies_network_failures_without_retry():
    from urllib.error import URLError

    opener = Opener(URLError("Temporary failure in name resolution"))
    adapter = FrontierHTTPAdapter(max_operations=1, opener_factory=lambda: opener)
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2026, 12, 29),
                   end_date=date(2026, 12, 29), trip_type="one_way")
    with pytest.raises(ProviderFailure) as caught:
        adapter.search(query)
    assert caught.value.code == "dns_failure"
    assert caught.value.diagnostic["stage"] == "flight_search"
    assert len(opener.calls) == 1


def test_http_adapter_has_bounded_rotating_scans_and_requires_selected_routes():
    adapter = FrontierHTTPAdapter(max_operations=2, opener_factory=lambda: Opener(Response(page([]))))
    query = Search(origins=["DFW"], destinations=["LAS", "DEN"],
                   start_date=date(2026, 12, 29), end_date=date(2026, 12, 31), trip_type="one_way")
    assert adapter.request_budget(query) == 4
    assert len(adapter._selected(adapter._operations(query))) == 2
    with pytest.raises(ProviderFailure) as caught:
        adapter.search(query.model_copy(update={"destinations": []}))
    assert caught.value.code == "configuration_missing"


def test_http_adapter_plan_exposes_only_bounded_route_date_work():
    adapter = FrontierHTTPAdapter(max_operations=2)
    query = Search(origins=["DFW"], destinations=["LAS", "DEN"],
                   start_date=date(2027, 1, 15), end_date=date(2027, 1, 17),
                   trip_type="round_trip", return_end_date=date(2027, 1, 18))
    selected = adapter.plan(query)
    assert len(selected) == 2
    assert selected == adapter.last_selected
    assert all(origin != destination and isinstance(day, date)
               for origin, destination, day in selected)


def test_http_adapter_uses_shared_redis_lock_for_single_request_concurrency():
    lock = DistributedLock()
    redis = LockRedis(lock)
    opener = Opener(Response(page([flight()])))
    adapter = FrontierHTTPAdapter(max_operations=1, opener_factory=lambda: opener,
                                  coordination_redis=redis)
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2026, 12, 29),
                   end_date=date(2026, 12, 29), trip_type="one_way")

    adapter.search(query)

    assert redis.requested == ("farewander:provider:request:frontier_http_unofficial", 360)
    assert lock.released is True and len(opener.calls) == 1


def test_http_adapter_does_not_query_if_shared_concurrency_lock_is_busy():
    redis = LockRedis(DistributedLock(acquired=False))
    opener = Opener(Response(page([flight()])))
    adapter = FrontierHTTPAdapter(max_operations=1, opener_factory=lambda: opener,
                                  coordination_redis=redis)
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2026, 12, 29),
                   end_date=date(2026, 12, 29), trip_type="one_way")

    with pytest.raises(ProviderFailure) as caught:
        adapter.search(query)

    assert caught.value.code == "budget_exhausted"
    assert caught.value.diagnostic["stage"] == "provider_concurrency"
    assert opener.calls == []


def test_http_provider_redirects_only_to_frontier_booking_host():
    handler = FrontierRedirectHandler()
    request = Request("https://booking.flyfrontier.com/Flight/InternalSelect")
    redirected = handler.redirect_request(request, None, 302, "Found", {},
                                          "https://booking.flyfrontier.com/Flight/Select")
    assert redirected.full_url == "https://booking.flyfrontier.com/Flight/Select"
    with pytest.raises(ProviderFailure) as caught:
        handler.redirect_request(request, None, 302, "Found", {}, "https://outside.example/result")
    assert caught.value.code == "access_blocked"
    assert caught.value.diagnostic["stage"] == "redirect"


def test_provider_pool_stops_after_denial_and_honors_retry_after():
    query = Search(origins=["DFW"], destinations=["LAS"], start_date=date(2026, 12, 29),
                   end_date=date(2026, 12, 29), trip_type="one_way")
    denied_opener = Opener(Response(b"", status=403))
    denied_adapter = FrontierHTTPAdapter(max_operations=1, opener_factory=lambda: denied_opener)
    denied_source = Source(denied_adapter, Capabilities(frozenset({"pass", "paid", "award"}),
                                                        False, 12, 1800, False))
    cache = SearchCache()
    cache.redis = BudgetRedis()
    pool = ProviderPool(cache, [denied_source])
    assert pool.observe(query, demo=False)[1] == [denied_adapter.name]
    assert pool.observe(query, demo=False)[1] == [denied_adapter.name]
    assert len(denied_opener.calls) == 1
    assert pool.health()[0]["access_blocked"] is True
    restarted_opener = Opener(Response(page([flight()])))
    restarted_adapter = FrontierHTTPAdapter(max_operations=1, opener_factory=lambda: restarted_opener)
    restarted_pool = ProviderPool(cache, [Source(
        restarted_adapter, Capabilities(frozenset({"pass", "paid", "award"}), False, 12, 1800, False))])
    assert restarted_pool.observe(query, demo=False)[1] == [restarted_adapter.name]
    assert restarted_opener.calls == []

    limited_opener = Opener(Response(b"", status=429, headers={"Retry-After": "71"}))
    limited_adapter = FrontierHTTPAdapter(max_operations=1, opener_factory=lambda: limited_opener)
    limited_source = Source(limited_adapter, Capabilities(frozenset({"pass", "paid", "award"}),
                                                          False, 12, 1800, False))
    limited_cache = SearchCache()
    limited_cache.redis = BudgetRedis()
    limited_pool = ProviderPool(limited_cache, [limited_source])
    before = monotonic()
    limited_pool.observe(query, demo=False)
    assert limited_source.retry_at >= before + 70
    later_opener = Opener(Response(page([flight()])))
    later_adapter = FrontierHTTPAdapter(max_operations=1, opener_factory=lambda: later_opener)
    later_pool = ProviderPool(limited_cache, [Source(
        later_adapter, Capabilities(frozenset({"pass", "paid", "award"}), False, 12, 1800, False))])
    assert later_pool.observe(query, demo=False)[1] == [later_adapter.name]
    assert later_opener.calls == []


def test_runtime_can_select_http_provider_without_network_or_secret_configuration(monkeypatch):
    monkeypatch.setenv("FARE_PROVIDER", "frontier_http")
    pool, provider, demo = make_provider_pool(SearchCache())
    assert isinstance(provider, FrontierHTTPAdapter)
    assert demo is False and pool.demo is False
    assert provider.last_operation_count == 0
    assert provider.request_budget(Search(origins=["DFW"], destinations=["LAS"],
                                          start_date=date(2026, 12, 29), end_date=date(2026, 12, 29),
                                          trip_type="one_way")) == 2


def test_runtime_rejects_removed_frontier_sdk_provider(monkeypatch):
    monkeypatch.setenv("FARE_PROVIDER", "frontier_flights_sdk")
    with pytest.raises(RuntimeError, match="fixture or frontier_http"):
        make_provider_pool(SearchCache())
