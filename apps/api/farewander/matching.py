import hashlib
from zoneinfo import ZoneInfo

from .models import Quote, ReturnStatus, Search, Trip, ZONES


def match_trips(query: Search, quotes: list[Quote]) -> list[Trip]:
    def local(dt, airport):
        return dt.astimezone(ZoneInfo(ZONES.get(airport, "UTC")))

    def usable(quote):
        if quote.capacity < query.party or len(quote.segments) - 1 > query.max_stops:
            return False
        if query.fare_mode != "mixed" and quote.fare_mode != query.fare_mode:
            return False
        for a, b in zip(quote.segments, quote.segments[1:]):
            minutes = (b.departure - a.arrival).total_seconds() / 60
            if not query.min_layover_minutes <= minutes <= query.max_layover_minutes:
                return False
        return True

    usable_quotes = [q for q in quotes if usable(q)]
    trips = []
    for out in usable_quotes:
        first, last = out.segments[0], out.segments[-1]
        departure = local(first.departure, first.origin)
        if (first.origin not in query.origins or last.destination not in query.destinations
                or not query.start_date <= departure.date() <= query.end_date
                or not query.departure_after <= departure.time() <= query.departure_before):
            continue
        returns = []
        if query.trip_type != "one_way":
            for back in usable_quotes:
                a, b = back.segments[0], back.segments[-1]
                if a.origin != last.destination or b.destination != first.origin:
                    continue
                stay = (a.departure - last.arrival).total_seconds() / 3600
                if stay < query.min_stay_hours or (query.max_stay_hours is not None and stay > query.max_stay_hours):
                    continue
                if not query.return_after <= local(a.departure, a.origin).time() <= query.return_before:
                    continue
                # Day trip must leave AND get home on the originating airport's calendar day.
                if query.trip_type == "same_day" and (
                    local(a.departure, a.origin).date() != local(last.arrival, last.destination).date()
                    or local(b.arrival, b.destination).date() != departure.date()
                ):
                    continue
                returns.append(back)
        for back in returns or [None]:
            if query.trip_type == "same_day" and back is None:
                continue
            complete = query.trip_type == "one_way" or back is not None
            cost = None
            if complete and out.total is not None and (back is None or back.total is not None):
                cost = out.total + (back.total if back else 0)
            total = cost * query.party if cost is not None else None
            if query.max_total_cents is not None and (total is None or total > query.max_total_cents):
                continue
            mode = "mixed" if back and back.fare_mode != out.fare_mode else out.fare_mode
            ident = hashlib.sha256(f"{out.id}/{back.id if back else 'none'}/{query.party}".encode()).hexdigest()[:20]
            trips.append(Trip(id=ident, outbound=out, inbound=back, party=query.party, fare_mode=mode,
                              return_status=back.return_status if back else ReturnStatus.UNKNOWN if query.trip_type == "one_way" else ReturnStatus.MISSING,
                              stay_hours=round((back.segments[0].departure - last.arrival).total_seconds() / 3600, 2) if back else None,
                              per_person_cents=cost, total_cents=total,
                              outbound_party_cents=out.total * query.party if out.total is not None else None))
    def sort_key(trip):
        price = trip.total_cents if trip.total_cents is not None else float("inf")
        travel = sum((q.segments[-1].arrival - q.segments[0].departure).total_seconds() for q in [trip.outbound, trip.inbound] if q)
        primary = price if query.sort == "price" else (trip.stay_hours if trip.stay_hours is not None else float("inf")) if query.sort == "stay" else travel
        return (primary, price, trip.outbound.segments[0].departure,
                trip.inbound.segments[0].departure if trip.inbound else trip.outbound.segments[0].departure, trip.id)
    return sorted(trips, key=sort_key)
