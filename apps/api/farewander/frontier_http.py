"""Optional, unofficial read-only adapter based on TBURK0/Fare-scraper.

This implementation uses ordinary HTTP GETs, does not authenticate, and never
tries to work around a challenge or refusal. Upstream MIT code attribution is
recorded in vendor-notices/Fare-scraper-LICENSE.
"""
import html
import http.cookiejar
import json
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

from .frontier_sdk import classify_failure
from .models import Quote, ReturnStatus, Search, Segment, ZONES
from .providers import ProviderFailure

BASE_URL = "https://booking.flyfrontier.com/Flight/InternalSelect"
USER_AGENT = "FareWander/0.1 (+https://farewander.net)"
FLIGHTDATA_RE = re.compile(r"FlightData\s*=\s*'(.*?)';", re.DOTALL)
CHALLENGE_MARKERS = (
    "access denied", "verify you are human", "captcha", "unusual traffic",
    "before you continue", "please verify", "not a robot",
)
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
HTTP_REQUESTS_PER_SEARCH = 2  # InternalSelect plus the booking site's normal redirect.
MIN_OPERATION_GAP_SECONDS = 5


def money_cents(value):
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ProviderFailure("parse_error", stage="flight_search") from None
    if not amount.is_finite() or amount <= 0:
        return None
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def miles_amount(value):
    if value is None or value in (0, "", -1, "-1"):
        return None
    try:
        miles = int(value)
    except (TypeError, ValueError):
        raise ProviderFailure("parse_error", stage="flight_search") from None
    return miles if miles > 0 else None


def parse_seats(value):
    if isinstance(value, int):
        return max(0, value)
    match = re.search(r"\d+", str(value or ""))
    return int(match.group()) if match else None


def parse_flightdata(page):
    if isinstance(page, bytes):
        page = page.decode("utf-8", errors="replace")
    match = FLIGHTDATA_RE.search(page or "")
    if not match:
        if any(marker in (page or "").lower() for marker in CHALLENGE_MARKERS):
            raise ProviderFailure("access_blocked", stage="flight_search", status_code=200)
        raise ProviderFailure("response_schema_failure", stage="flight_search", status_code=200,
                              missing_fields=["FlightData"])
    try:
        payload = json.loads(html.unescape(match.group(1)))
    except (TypeError, ValueError):
        raise ProviderFailure("parse_error", stage="flight_search", status_code=200,
                              missing_fields=["FlightData.json"]) from None
    if not isinstance(payload, dict) or "journeys" not in payload:
        raise ProviderFailure("response_schema_failure", stage="flight_search", status_code=200,
                              missing_fields=["journeys"])
    journeys = payload["journeys"]
    if journeys is None:
        return []
    if not isinstance(journeys, list):
        raise ProviderFailure("response_schema_failure", stage="flight_search", status_code=200,
                              missing_fields=["journeys"])
    flights = []
    for journey in journeys:
        if not isinstance(journey, dict) or "flights" not in journey:
            raise ProviderFailure("response_schema_failure", stage="flight_search", status_code=200,
                                  missing_fields=["journeys[].flights"])
        if journey.get("isReturnTrip"):
            continue
        entries = journey["flights"]
        if entries is None:
            continue
        if not isinstance(entries, list):
            raise ProviderFailure("response_schema_failure", stage="flight_search", status_code=200,
                                  missing_fields=["journeys[].flights"])
        flights.extend(entries)
    return flights


def _datetime(raw, formatted, airport, field):
    from zoneinfo import ZoneInfo

    zone = ZONES.get(airport)
    patterns = (
        "%m/%d/%Y %I:%M %p", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%y %I:%M %p",
        "%b %d, %Y %I:%M %p", "%a, %b %d, %Y %I:%M %p",
        "%A, %B %d, %Y %I:%M %p",
    )
    for value in (raw, formatted):
        if not isinstance(value, str):
            continue
        parsed = None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            for pattern in patterns:
                try:
                    parsed = datetime.strptime(value.strip(), pattern)
                    break
                except ValueError:
                    continue
        if parsed is None:
            continue
        if parsed.tzinfo is None:
            if not zone:
                continue
            parsed = parsed.replace(tzinfo=ZoneInfo(zone))
        return parsed.astimezone(UTC)
    raise ProviderFailure("parse_error", stage="flight_search",
                          missing_fields=[f"{field}/formatted-time"])


def _segment_rows(flight, requested_origin, requested_destination):
    legs = flight.get("legs")
    if not isinstance(legs, list) or not legs:
        raise ProviderFailure("response_schema_failure", stage="flight_search",
                              missing_fields=["flight.legs"])
    segments = []
    for leg in legs:
        if not isinstance(leg, dict):
            raise ProviderFailure("response_schema_failure", stage="flight_search",
                                  missing_fields=["flight.legs[]"])
        origin = str(leg.get("departureStation") or "").upper()
        destination = str(leg.get("arrivalStation") or "").upper()
        number = str(leg.get("flightNumber") or "").strip()
        carrier = str(leg.get("carrierCode") or "F9").upper()
        if not origin or not destination or not number:
            raise ProviderFailure("response_schema_failure", stage="flight_search",
                                  missing_fields=["leg.departureStation", "leg.arrivalStation", "leg.flightNumber"])
        segments.append(Segment(
            origin=origin, destination=destination,
            departure=_datetime(leg.get("departureDate"), leg.get("departureDateFormatted"), origin,
                                "leg.departureDate"),
            arrival=_datetime(leg.get("arrivalDate"), leg.get("arrivalDateFormatted"), destination,
                              "leg.arrivalDate"),
            flight_number=f"{carrier} {number}", operating_carrier=carrier,
            base_cents=0, taxes_cents=None, mandatory_fees_cents=None,
        ))
    if segments[0].origin != requested_origin or segments[-1].destination != requested_destination:
        raise ProviderFailure("response_schema_failure", stage="flight_search",
                              missing_fields=["flight.route_identity"])
    return segments


def normalize_flights(flights, origin, destination, party, observed_at):
    quotes = []
    for flight in flights:
        if not isinstance(flight, dict):
            raise ProviderFailure("response_schema_failure", stage="flight_search",
                                  missing_fields=["journeys[].flights[]"])
        segments = _segment_rows(flight, origin, destination)
        stops = max(0, len(segments) - 1)
        flight_number = "+".join(s.flight_number for s in segments)
        seats = parse_seats(flight.get("goWildFareSeatsRemaining"))
        common = {
            "segments": segments, "stops": stops, "capacity": party,
            "return_status": ReturnStatus.UNKNOWN,
            "source": "frontier_http_unofficial", "confidence": "provider_observed",
            "observed_at": observed_at, "currency": "USD",
            "conditions": "Unofficial Frontier website observation; not endorsed by Frontier. "
                          "Requested party size was included. Taxes, fees and baggage may be incomplete; "
                          "recheck directly. Not a booking.",
        }
        for fare_key, tier, mode in (
            ("standardFare", "standard", "paid"),
            ("discountDenFare", "discounted", "paid"),
        ):
            try:
                amount = money_cents(flight.get(fare_key))
            except ProviderFailure:
                raise ProviderFailure("parse_error", stage="flight_search",
                                      missing_fields=[fare_key]) from None
            if amount is not None:
                quotes.append(Quote(
                    id=f"{origin}-{destination}-{segments[0].departure.date()}-{flight_number}-{tier}",
                    fare_mode=mode, fare_tier=tier, reported_total_cents=amount,
                    price_basis="per_person", **common,
                ))
        try:
            gowild = money_cents(flight.get("goWildFare")) if flight.get("isGoWildFareEnabled") else None
        except ProviderFailure:
            raise ProviderFailure("parse_error", stage="flight_search",
                                  missing_fields=["goWildFare"]) from None
        if gowild is not None and (seats is None or seats >= party):
            quotes.append(Quote(
                id=f"{origin}-{destination}-{segments[0].departure.date()}-{flight_number}-go_wild",
                fare_mode="pass", fare_tier="go_wild", reported_total_cents=gowild,
                price_basis="per_person", capacity=seats if seats is not None else party,
                **{key: value for key, value in common.items() if key != "capacity"},
            ))
        try:
            miles = miles_amount(flight.get("milesFare"))
        except ProviderFailure:
            raise ProviderFailure("parse_error", stage="flight_search",
                                  missing_fields=["milesFare"]) from None
        if miles is not None:
            try:
                fees = money_cents(flight.get("milesFees"))
            except ProviderFailure:
                raise ProviderFailure("parse_error", stage="flight_search",
                                      missing_fields=["milesFees"]) from None
            quotes.append(Quote(
                id=f"{origin}-{destination}-{segments[0].departure.date()}-{flight_number}-award",
                fare_mode="award", fare_tier="award", miles=miles, miles_fees_cents=fees,
                reported_total_cents=fees, price_basis="per_person", **common,
            ))
    return quotes


class FrontierHTTPAdapter:
    """Bounded GET-only Frontier adapter. Any explicit refusal is terminal."""

    name = "frontier_http_unofficial"
    confidence = "provider_observed"

    def __init__(self, *, max_operations=6, opener_factory=None):
        self.max_operations = max(1, min(30, int(max_operations)))
        self._opener_factory = opener_factory or self._new_opener
        self._lock = threading.Lock()
        self._last_operation_at = 0.0
        self.last_operation_count = 0
        self.last_partial = False
        self.last_diagnostic = None

    @staticmethod
    def _new_opener():
        return build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def health(self):
        return {"source": self.name, "mode": "unofficial_provider_observed", "verified": False,
                "bookable": False, "last_operation_count": self.last_operation_count,
                "last_partial": self.last_partial, "last_diagnostic": self.last_diagnostic}

    def _operations(self, query):
        if not query.origins or not query.destinations:
            raise ProviderFailure("configuration_missing", stage="route_selection",
                                  missing_fields=["selected origins and destinations"])
        routes = [(origin, destination) for origin in query.origins for destination in query.destinations
                  if origin != destination]
        if not routes:
            return []
        operations = []
        for origin, destination in routes:
            day = query.start_date
            while day <= query.end_date:
                operations.append((origin, destination, day))
                day += timedelta(days=1)
        if query.trip_type != "one_way":
            ret_end = query.return_end_date or query.end_date
            return_routes = [(destination, origin) for origin, destination in routes]
            if query.alternate_returns:
                from .models import alternate_airports

                return_routes.extend((nearby, origin) for origin, destination in routes
                                     for nearby in alternate_airports(destination))
            for origin, destination in return_routes:
                day = query.start_date
                while day <= ret_end:
                    operations.append((origin, destination, day))
                    day += timedelta(days=1)
        return operations

    def request_budget(self, query):
        try:
            operations = min(len(self._operations(query)), self.max_operations)
            return max(1, operations) * HTTP_REQUESTS_PER_SEARCH
        except ProviderFailure:
            return HTTP_REQUESTS_PER_SEARCH

    def _selected(self, operations):
        count = min(len(operations), self.max_operations)
        if count == len(operations):
            return operations
        interval = 43200
        start = (int(time.time()) // interval * count) % len(operations)
        return (operations[start:] + operations[:start])[:count]

    def _fetch(self, origin, destination, travel_date, party):
        query = urlencode({
            "o1": origin, "d1": destination,
            "dd1": travel_date.strftime("%b %d, %Y"),
            "ADT": party, "mon": "true", "promo": "",
        })
        url = f"{BASE_URL}?{query}"
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"}, method="GET")
        stage = "flight_search"
        response = None
        try:
            with self._opener_factory().open(request, timeout=20) as response:
                status = int(response.status)
                headers = response.headers
                body = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            status = int(exc.code)
            headers = exc.headers or {}
            body = b""
        except Exception as exc:
            failure = classify_failure(exc)
            raise ProviderFailure(failure.code, stage=stage) from None
        retry_after = headers.get("Retry-After") if headers else None
        content_type = headers.get("Content-Type") if headers else None
        diagnostic = {"stage": stage, "http_status": status,
                      "retry_after": retry_after[:128] if isinstance(retry_after, str) else None,
                      "content_type": content_type[:128] if isinstance(content_type, str) else None,
                      "response_bytes": len(body), "missing_fields": []}
        self.last_diagnostic = diagnostic

        def fail(code):
            raise ProviderFailure(
                code, stage=stage, status_code=status,
                retry_after=diagnostic["retry_after"], content_type=diagnostic["content_type"],
                response_bytes=diagnostic["response_bytes"], missing_fields=diagnostic["missing_fields"],
            )

        if status == 429:
            fail("rate_limited")
        if status in (403, 406, 999):
            fail("access_blocked")
        if status == 401:
            fail("authentication")
        if 500 <= status <= 599:
            fail("upstream_server_failure")
        if status != 200:
            fail("upstream_error")
        if len(body) > MAX_RESPONSE_BYTES:
            diagnostic["missing_fields"] = ["response_size_limit"]
            self.last_diagnostic = diagnostic
            fail("response_schema_failure")
        try:
            page = body.decode("utf-8", errors="replace")
        except Exception:
            raise ProviderFailure("parse_error", stage=stage, status_code=status) from None
        try:
            flights = parse_flightdata(page)
        except ProviderFailure as exc:
            exc.diagnostic["content_type"] = diagnostic["content_type"]
            exc.diagnostic["response_bytes"] = diagnostic["response_bytes"]
            self.last_diagnostic = exc.diagnostic
            raise
        return flights

    def search(self, query: Search):
        operations = self._operations(query)
        selected = self._selected(operations)
        self.last_partial = len(selected) < len(operations)
        self.last_operation_count = 0
        if not selected:
            return []
        observed_at = datetime.now(UTC)
        quotes = []
        # One in-flight Frontier request per adapter instance; no retry on any error.
        with self._lock:
            for origin, destination, travel_date in selected:
                if self._last_operation_at:
                    remaining = MIN_OPERATION_GAP_SECONDS - (time.monotonic() - self._last_operation_at)
                    if remaining > 0:
                        time.sleep(remaining)
                self._last_operation_at = time.monotonic()
                self.last_operation_count += 1
                flights = self._fetch(origin, destination, travel_date, query.party)
                try:
                    quotes.extend(normalize_flights(flights, origin, destination, query.party, observed_at))
                except ProviderFailure as exc:
                    diagnostic = self.last_diagnostic or {}
                    if exc.diagnostic.get("http_status") is None:
                        for key in ("http_status", "content_type", "response_bytes", "retry_after"):
                            if diagnostic.get(key) is not None:
                                exc.diagnostic[key] = diagnostic[key]
                    self.last_diagnostic = exc.diagnostic
                    raise
        return quotes
