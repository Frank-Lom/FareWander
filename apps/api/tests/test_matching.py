from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo
import pytest
from pydantic import ValidationError
from farewander.matching import match_trips
from farewander.models import Search, Segment
from farewander.providers import FixtureProvider, booking_window_open


def run(**kw):
    q = Search(**kw)
    return match_trips(q, FixtureProvider().search(q))


def test_fixture_contract_deterministic():
    q = Search()
    a, b = FixtureProvider().search(q), FixtureProvider().search(q)
    assert a == b
    for quote in a:
        assert quote.source == "fixture" and quote.confidence == "demo"
        assert quote.observed_at.tzinfo
        assert all(s.arrival > s.departure for s in quote.segments)
    assert FixtureProvider().health()["upstream_requests"] == 0


def test_party_total_and_sort():
    trips = run(destinations=["LAS"])
    totals = [t.total_cents for t in trips if t.total_cents is not None]
    assert totals == sorted(totals)
    for trip in trips:
        assert trip.total_cents == (trip.per_person_cents * 2 if trip.per_person_cents is not None else None)
        assert trip.demo and not trip.bookable and trip.booking_url is None
    assert trips[0].total_cents == 5960


def test_budget_whole_party():
    assert run(destinations=["LAS"], max_total_cents=5960)
    assert not run(destinations=["LAS"], max_total_cents=5959)


def test_mixed_paid_return():
    trips = run(destinations=["SRQ"])
    assert any(t.fare_mode == "mixed" and t.inbound.fare_mode == "paid" for t in trips)
    pass_only = run(destinations=["SRQ"], fare_mode="pass")
    assert pass_only and all(t.inbound is None and t.total_cents is None and t.return_status == "not_found" for t in pass_only)


def test_missing_return_and_unknown_fees():
    trips = run(destinations=["LGA"])
    assert trips and all(t.inbound is None and t.total_cents is None for t in trips)
    unknowns = [t for t in run(destinations=["MCO"], trip_type="one_way") if t.outbound.segments[0].mandatory_fees_cents is None]
    assert unknowns and all(t.total_cents is None for t in unknowns)
    assert not any(t.outbound.segments[0].mandatory_fees_cents is None for t in run(destinations=["MCO"], trip_type="one_way", max_total_cents=100000))


def test_multi_segment_pricing_and_layovers():
    trips = run(destinations=["LAS"], trip_type="one_way")
    connecting = [t for t in trips if len(t.outbound.segments) == 2]
    assert connecting and connecting[0].per_person_cents == 2980
    assert not any(len(t.outbound.segments) > 1 for t in run(destinations=["LAS"], max_stops=0))
    assert not any(len(t.outbound.segments) > 1 for t in run(destinations=["LAS"], min_layover_minutes=90))


def test_same_day_never_overnight_home():
    trips = run(destinations=["DTW", "LAS"], trip_type="same_day")
    assert trips
    for t in trips:
        assert t.outbound.segments[0].departure.astimezone(ZoneInfo("America/Chicago")).date() == t.inbound.segments[-1].arrival.astimezone(ZoneInfo("America/Chicago")).date()
        assert t.outbound.segments[0].departure.hour != 5  # fixture 23:00 local overnight outbound excluded


def test_min_max_stay_and_unlimited():
    limited = run(destinations=["DTW"], min_stay_hours=24, max_stay_hours=30)
    unlimited = run(destinations=["DTW"], min_stay_hours=24)
    assert limited and len(unlimited) > len(limited)
    assert all(24 <= t.stay_hours <= 30 for t in limited if t.inbound)


def test_two_party_not_one_seat_multiplication():
    trips = run(destinations=["JFK"], fare_mode="pass", party=2)
    assert trips and all(t.inbound is None for t in trips)
    assert any(t.inbound is not None for t in run(destinations=["JFK"], fare_mode="pass", party=1))


def test_local_time_bounds_and_arbitrary_airport():
    trips = run(destinations=["LAS"], departure_after="08:00", departure_before="10:00")
    assert trips and all(t.outbound.fare_mode == "paid" for t in trips)
    assert run(origins=["ABC"], destinations=["XYZ"]) == []
    assert Search(origins=[" dfw", "DFW"]).origins == ["DFW"]


@pytest.mark.parametrize("day", [date(2027, 3, 14), date(2027, 11, 7)])
def test_window_dst_calendar_not_24h(day):
    zone = ZoneInfo("America/Chicago")
    departure = datetime.combine(day, datetime.min.time().replace(hour=23), zone)
    now = datetime.combine(day - timedelta(days=1), datetime.min.time(), zone)
    assert booking_window_open(departure, "America/Chicago", now)
    assert not booking_window_open(departure, "America/Chicago", now - timedelta(seconds=1))


def test_international_ten_day_window_and_utc_boundary():
    dep = datetime(2027, 1, 15, 3, tzinfo=UTC)  # Jan 14 in DFW
    assert booking_window_open(dep, "America/Chicago", datetime(2027, 1, 4, 6, tzinfo=UTC), True)
    assert not booking_window_open(dep, "America/Chicago", datetime(2027, 1, 4, 5, 59, tzinfo=UTC), True)


@pytest.mark.parametrize("kwargs", [{"party": 0}, {"min_stay_hours": 10, "max_stay_hours": 2}, {"end_date": "2028-01-01"}, {"origins": ["BAD!"]}, {"departure_after": "23:00", "departure_before": "01:00"}])
def test_invalid_constraints(kwargs):
    with pytest.raises(ValidationError):
        Search(**kwargs)


def test_reject_naive_flight_times():
    with pytest.raises(ValidationError):
        Segment(origin="DFW", destination="LAS", departure=datetime(2027, 1, 1), arrival=datetime(2027, 1, 2), flight_number="DEMO", base_cents=1)


def test_anywhere_and_reverse_search_use_fixture_routes():
    anywhere = run(destinations=[], trip_type="one_way")
    assert {"LAS", "TPA", "SRQ"} <= {t.outbound.segments[-1].destination for t in anywhere}
    inbound = run(origins=[], destinations=["DFW"], trip_type="one_way")
    assert len({t.outbound.segments[0].origin for t in inbound}) >= 5
    assert all(t.outbound.segments[-1].destination == "DFW" and t.inbound is None for t in inbound)


def test_separate_return_horizon_and_paid_fallback():
    options = dict(destinations=["SRQ"], end_date="2027-01-15",
                   min_stay_hours=24, return_fare="paid")
    assert not run(**options)
    trips = run(**options, return_end_date="2027-01-20")
    assert trips
    assert all(t.inbound and t.inbound.fare_mode == "paid" and t.stay_hours >= 24 for t in trips)
    assert any(t.fare_mode == "mixed" for t in trips)
    assert all(t.outbound.segments[0].departure.date().day == 15 for t in trips)


@pytest.mark.parametrize("sort", ["price", "stay", "longest", "travel"])
def test_top_k_matches_full_rank_and_exact_count(sort):
    from farewander.matching import ranked_trips
    query = Search(sort=sort, destinations=["LAS", "LGA", "MCO"])
    quotes = FixtureProvider().search(query)
    full = match_trips(query, quotes)
    top, total = ranked_trips(query, quotes, limit=7)
    assert total == len(full) > 7
    assert top == full[:7]
