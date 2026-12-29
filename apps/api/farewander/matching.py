import hashlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from heapq import nsmallest
from zoneinfo import ZoneInfo

from .models import Quote, ReturnStatus, Search, Trip, ZONES, alternate_airports


@dataclass(slots=True)
class Leg:
    quote: Quote
    origin: str
    destination: str
    departure: datetime
    arrival: datetime
    local_departure: datetime
    local_arrival: datetime
    total: int | None
    duration: float

    @classmethod
    def from_quote(cls, quote):
        first, last = quote.segments[0], quote.segments[-1]
        return cls(quote, first.origin, last.destination, first.departure, last.arrival,
                   first.departure.astimezone(ZoneInfo(ZONES.get(first.origin, "UTC"))),
                   last.arrival.astimezone(ZoneInfo(ZONES.get(last.destination, "UTC"))),
                   quote.total, (last.arrival - first.departure).total_seconds())


def usable(query, quote):
    stops = quote.stops if quote.stops is not None else len(quote.segments) - 1
    if quote.capacity < query.party or stops > query.max_stops:
        return False
    if (query.fare_mode == "mixed" and quote.fare_mode == "award") or (
        query.fare_mode != "mixed" and quote.fare_mode != query.fare_mode
    ):
        return False
    for first, second in zip(quote.segments, quote.segments[1:]):
        minutes = (second.departure - first.arrival).total_seconds() / 60
        if not query.min_layover_minutes <= minutes <= query.max_layover_minutes:
            return False
    return True


def eligible_returns(query, outbound, reverse_legs):
    return_end = query.return_end_date or query.end_date
    for back in reverse_legs:
        departure = back.local_departure
        if not query.start_date <= departure.date() <= return_end:
            continue
        if not query.return_after <= departure.time() <= query.return_before:
            continue
        if not query.return_arrival_after <= back.local_arrival.time() <= query.return_arrival_before:
            continue
        if query.return_fare != "any" and back.quote.fare_mode != query.return_fare:
            continue
        stay = (back.departure - outbound.arrival).total_seconds() / 3600
        transfer_hours = 3 if back.origin != outbound.destination else 0
        if stay < query.min_stay_hours + transfer_hours:
            continue
        if query.max_stay_hours is not None and stay > query.max_stay_hours:
            continue
        if query.trip_type == "same_day" and (
            departure.date() != outbound.local_arrival.date()
            or back.local_arrival.date() != outbound.local_departure.date()
        ):
            continue
        yield back, round(stay, 2)


def ranked_trips(query: Search, quotes: list[Quote], *, limit=None, known_price_only=False, calendar=None):
    """Return the best trips and exact count, materializing models only for retained matches."""
    legs = [Leg.from_quote(quote) for quote in quotes if usable(query, quote)]
    routes = defaultdict(list)
    if query.trip_type != "one_way":
        for leg in legs:
            routes[leg.origin, leg.destination].append(leg)

    count = 0

    def candidates():
        nonlocal count
        for out in legs:
            departure = out.local_departure
            if query.origins and out.origin not in query.origins:
                continue
            if query.destinations and out.destination not in query.destinations:
                continue
            if not query.start_date <= departure.date() <= query.end_date:
                continue
            if not query.departure_after <= departure.time() <= query.departure_before:
                continue
            if not query.arrival_after <= out.local_arrival.time() <= query.arrival_before:
                continue
            if query.trip_type == "one_way":
                returns = [(None, None)]
            else:
                reverse = routes[out.destination, out.origin]
                if query.alternate_returns and query.trip_type == "round_trip":
                    reverse = reverse + [leg for airport in sorted(alternate_airports(out.destination))
                                         for leg in routes[airport, out.origin]]
                returns = list(eligible_returns(query, out, reverse))
                if not returns and query.trip_type == "round_trip" and query.return_fare == "any":
                    returns = [(None, None)]
            for back, stay in returns:
                cost = None
                if out.total is not None:
                    if back is not None and back.total is not None:
                        cost = out.total + back.total
                    elif query.trip_type == "one_way":
                        cost = out.total
                total = cost * query.party if cost is not None else None
                alternate = back is not None and back.origin != out.destination
                # Ground transfer costs are unknown and excluded from the flight subtotal.
                if alternate and (known_price_only or query.max_total_cents is not None):
                    continue
                if total is None and (known_price_only or query.max_total_cents is not None):
                    continue
                if query.max_total_cents is not None and total > query.max_total_cents:
                    continue
                price = total if total is not None else float("inf")
                primary = price
                if query.sort == "stay":
                    primary = stay if stay is not None else float("inf")
                elif query.sort == "longest":
                    primary = -stay if stay is not None else float("inf")
                elif query.sort == "travel":
                    primary = out.duration + (back.duration if back else 0)
                raw_id = f"{out.quote.id}/{back.quote.id if back else 'none'}/{query.party}"
                ident = hashlib.sha256(raw_id.encode()).hexdigest()[:20]
                key = (primary, price, out.departure, back.departure if back else out.departure, ident)
                count += 1
                if calendar is not None:
                    day = calendar[departure.date()]
                    day["matches"] += 1
                    if back is not None or query.trip_type == "one_way":
                        mode = "mixed" if back and back.quote.fare_mode != out.quote.fare_mode else out.quote.fare_mode
                        day["complete"] += 1
                        if mode == "pass":
                            day["pass_matches"] += 1
                        if total is not None and not alternate:
                            current = day["prices"].get(mode)
                            if current is None or total < current:
                                day["prices"][mode] = total
                        if mode == "award" and not alternate:
                            award_miles = (out.quote.miles or 0) + ((back.quote.miles or 0) if back else 0)
                            current_miles = day.setdefault("award_miles", {}).get("award")
                            if current_miles is None or award_miles * query.party < current_miles:
                                day["award_miles"]["award"] = award_miles * query.party
                yield key, out, back, stay, cost, total

    if limit is not None:
        best = nsmallest(limit, candidates(), key=lambda item: item[0])
    else:
        best = sorted(candidates(), key=lambda item: item[0])

    trips = []
    for key, out, back, stay, cost, total in best:
        mode = out.quote.fare_mode
        if back and back.quote.fare_mode != mode:
            mode = "mixed"
        status = ReturnStatus.UNKNOWN if query.trip_type == "one_way" else ReturnStatus.MISSING
        if back:
            status = back.quote.return_status
        award = out.quote.fare_mode == "award" and (back is None or back.quote.fare_mode == "award")
        miles_person = (out.quote.miles or 0) + ((back.quote.miles or 0) if back else 0) if award else None
        source = out.quote.source if not back or out.quote.source == back.quote.source else (
            f"{out.quote.source} + {back.quote.source}"
        )
        confidence = out.quote.confidence if not back or out.quote.confidence == back.quote.confidence else "unverified"
        trips.append(Trip(id=key[-1], outbound=out.quote, inbound=back.quote if back else None,
                          party=query.party, fare_mode=mode, return_status=status, stay_hours=stay,
                          alternate_return=bool(back and back.origin != out.destination),
                          per_person_cents=cost, total_cents=total,
                          outbound_party_cents=out.total * query.party if out.total is not None else None,
                          award_miles_per_person=miles_person,
                          award_miles_party=miles_person * query.party if miles_person is not None else None,
                          source=source, confidence=confidence, booking_url=out.quote.booking_url,
                          demo=out.quote.confidence == "demo" and (not back or back.quote.confidence == "demo")))
    return trips, count


def match_trips(query: Search, quotes: list[Quote]) -> list[Trip]:
    return ranked_trips(query, quotes)[0]
