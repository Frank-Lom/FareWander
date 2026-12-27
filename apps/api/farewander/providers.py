"""No external network access. All schedules and prices are original synthetic fixtures."""
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from .models import Quote, ReturnStatus, Search, Segment, ZONES

OBSERVED_AT = datetime(2026, 12, 1, tzinfo=UTC)


class Provider(Protocol):
    name: str
    def search(self, query: Search) -> list[Quote]: ...
    def health(self) -> dict: ...


def booking_window_open(departure: datetime, origin_zone: str, now: datetime, international=False):
    """Illustrative standard calendar window; never a determination of inventory."""
    zone = ZoneInfo(origin_zone)
    days = 10 if international else 1
    return now.astimezone(zone).date() >= departure.astimezone(zone).date() - timedelta(days=days)


class FixtureProvider:
    name = "fixture"

    def health(self):
        return {"source": self.name, "mode": "demo", "live_enabled": False,
                "observed_at": OBSERVED_AT.isoformat(), "upstream_requests": 0,
                "rate_limit_per_minute": 60, "status": "synthetic"}

    def search(self, query: Search) -> list[Quote]:
        flights = []
        # DFW is a fixture origin, not an application limitation. Unsupported routes return an empty list.
        if "DFW" not in query.origins:
            return flights
        destinations = {"LAS": (2, 1490), "DTW": (3, 1890), "SRQ": (3, 2190),
                        "JFK": (4, 2490), "LGA": (4, 2590), "EWR": (4, 2290),
                        "DEN": (2, 1690), "MCO": (3, 1990)}

        def quote(origin: str, destination: str, day: date, hour: int, duration: int,
                  mode: str, cents: int, suffix: str, capacity=4, connecting=False, unknown=False):
            departure = datetime.combine(day, time(hour), ZoneInfo(ZONES[origin])).astimezone(UTC)
            segments = []
            if connecting:
                middle = departure + timedelta(hours=2)
                segments.append(Segment(origin=origin, destination="DEN", departure=departure,
                                        arrival=middle, flight_number="DEMO101", base_cents=1,
                                        taxes_cents=1489, mandatory_fees_cents=0))
                departure2 = middle + timedelta(hours=1)
                segments.append(Segment(origin="DEN", destination=destination, departure=departure2,
                                        arrival=departure2 + timedelta(hours=2), flight_number="DEMO102",
                                        base_cents=1, taxes_cents=1489, mandatory_fees_cents=0))
            else:
                segments.append(Segment(origin=origin, destination=destination, departure=departure,
                                        arrival=departure + timedelta(hours=duration), flight_number="DEMO201",
                                        base_cents=1 if mode == "pass" else cents - 1489,
                                        taxes_cents=1489, mandatory_fees_cents=None if unknown else cents - 1490 if mode == "pass" else 0))
            return Quote(id=f"{origin}-{destination}-{day}-{hour}-{mode}-{suffix}", segments=segments,
                         fare_mode=mode, capacity=capacity, observed_at=OBSERVED_AT,
                         return_status=ReturnStatus.ELIGIBLE)

        for offset in range((query.end_date - query.start_date).days + 1):
            day = query.start_date + timedelta(days=offset)
            for destination, (duration, cents) in destinations.items():
                if destination not in query.destinations:
                    continue
                flights.append(quote("DFW", destination, day, 7, duration, "pass", cents, "out"))
                flights.append(quote("DFW", destination, day, 9, duration, "paid", 8900 + cents, "out"))
                if destination == "LAS":
                    flights.append(quote("DFW", destination, day, 6, 5, "pass", cents, "connection", connecting=True))
                    flights.append(quote("DFW", destination, day, 23, 3, "pass", cents, "overnight"))
                if destination == "MCO":
                    flights.append(quote("DFW", destination, day, 11, duration, "pass", cents, "unknown", unknown=True))
                # SRQ intentionally has only paid returns. LGA simulates no return at all.
                if destination != "LGA":
                    if destination != "SRQ":
                        flights.append(quote(destination, "DFW", day, 19, duration, "pass", cents, "back",
                                             capacity=1 if destination == "JFK" else 4))
                    flights.append(quote(destination, "DFW", day, 21, duration, "paid", 7900 + cents, "back"))
        return flights
