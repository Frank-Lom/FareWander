"""Optional adapter over the pinned MIT `flights` Frontier provider.

This wrapper does not add an HTTP client or browser path. It maps the upstream
SDK's DayFare and Flight model outputs into FareWander quotes and fails closed
on access errors. Automated use is disabled unless an operator explicitly
selects this provider and confirms that the access method is permitted.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import os
import re
import threading
import time
from typing import Any
from zoneinfo import ZoneInfo

from .models import Quote, ReturnStatus, Search, Segment, ZONES
from .providers import ProviderFailure


def cents(value: Any) -> int | None:
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0:
            raise InvalidOperation
        return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, TypeError):
        raise ProviderFailure("parse_error") from None


def aware_datetime(value: str, airport: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            zone = ZONES.get(airport)
            if not zone:
                raise ValueError
            parsed = parsed.replace(tzinfo=ZoneInfo(zone))
        return parsed
    except (AttributeError, TypeError, ValueError):
        raise ProviderFailure("parse_error") from None


class FrontierFlightsAdapter:
    name = "frontier_flights_sdk"
    confidence = "provider_observed"

    def __init__(self, client=None, *, max_operations=20):
        self._client = client
        self.max_operations = max(1, min(64, int(max_operations)))
        self.last_operation_count = 0
        self.last_partial = False
        self.last_diagnostic = None

    def health(self):
        return {"source": self.name, "mode": "provider_observed", "verified": False,
                "bookable": False, "last_partial": self.last_partial,
                "last_operation_count": self.last_operation_count,
                "last_diagnostic": self.last_diagnostic}

    @staticmethod
    def _stage(url, payload):
        operation = payload.get("operationName") if isinstance(payload, dict) else None
        if url.endswith("/api/environment"):
            return "environment_bootstrap"
        if operation == "RetrieveAnonymousToken":
            return "anonymous_token"
        if operation in {"UiOriginAirportListSetSingleton", "GetDestination"}:
            return "route_discovery"
        if operation == "UpdateAvailability":
            return "flight_search"
        if "NFAvailabilityLowfareSearch" in url:
            return "calendar_search"
        return "provider_request"

    @staticmethod
    def _status_failure(status):
        if status == 401:
            return "authentication"
        if status in {403, 406}:
            return "access_blocked"
        if status == 429:
            return "rate_limited"
        if 500 <= status <= 599:
            return "upstream_server_failure"
        if status != 200:
            return "upstream_error"
        return None

    def _record_response(self, response, stage, operation):
        status = int(response.status_code)
        headers = response.headers or {}
        retry_after = headers.get("Retry-After")
        content_type = headers.get("Content-Type")
        response_bytes = len(response.content) if isinstance(response.content, bytes) else None
        diagnostic = {"stage": stage, "http_status": status, "retry_after": retry_after,
                      "content_type": content_type, "response_bytes": response_bytes,
                      "missing_fields": [], "failure_code": self._status_failure(status)}
        if status != 200:
            self.last_diagnostic = diagnostic
            return
        try:
            payload = response.json()
        except Exception:
            diagnostic["failure_code"] = "parse_error"
            self.last_diagnostic = diagnostic
            return
        if not isinstance(payload, dict):
            diagnostic["failure_code"] = "response_schema_failure"
            diagnostic["missing_fields"] = ["root_object"]
        elif stage == "environment_bootstrap":
            if not isinstance(payload.get("BFF_SUBSCRIPTION_KEY"), str) or not payload["BFF_SUBSCRIPTION_KEY"].strip():
                diagnostic["failure_code"] = "configuration_missing"
                diagnostic["missing_fields"] = ["BFF_SUBSCRIPTION_KEY"]
        elif stage == "calendar_search":
            data = payload.get("data")
            if not isinstance(data, dict) or not isinstance(data.get("results"), dict):
                diagnostic["failure_code"] = "response_schema_failure"
                diagnostic["missing_fields"] = ["data.results"]
        elif operation and not payload.get("errors"):
            data = payload.get("data")
            if not isinstance(data, dict):
                diagnostic["failure_code"] = "response_schema_failure"
                diagnostic["missing_fields"] = ["data"]
            else:
                expected = {
                    "RetrieveAnonymousToken": "uiRetrieveAnonymousTokenSetSingleton",
                    "UiOriginAirportListSetSingleton": "uiOriginAirportListSetSingleton",
                    "GetDestination": "uiDestinationAirportListSetSingleton",
                    "UpdateAvailability": "updateUiAvailabilitySetSingleton",
                }.get(operation)
                node = data.get(expected) if expected else None
                if not isinstance(node, dict):
                    diagnostic["failure_code"] = "response_schema_failure"
                    diagnostic["missing_fields"] = [f"data.{expected}"] if expected else ["data"]
                elif operation == "RetrieveAnonymousToken":
                    token_data = node.get("data")
                    if not isinstance(token_data, dict) or not token_data.get("authToken"):
                        diagnostic["failure_code"] = "authentication"
                        diagnostic["missing_fields"] = [f"data.{expected}.data.authToken"]
                else:
                    field = {"UiOriginAirportListSetSingleton": "getOriginData",
                             "GetDestination": "getDestinationData",
                             "UpdateAvailability": "departureTrips"}[operation]
                    if not isinstance(node.get(field), list):
                        diagnostic["failure_code"] = "response_schema_failure"
                        diagnostic["missing_fields"] = [f"data.{expected}.{field}"]
        self.last_diagnostic = diagnostic

    def _failure(self, exc):
        diagnostic = self.last_diagnostic or {}
        code = diagnostic.get("failure_code") or classify_failure(exc).code
        return ProviderFailure(
            code, stage=diagnostic.get("stage"), status_code=diagnostic.get("http_status"),
            retry_after=diagnostic.get("retry_after"), content_type=diagnostic.get("content_type"),
            response_bytes=diagnostic.get("response_bytes"), missing_fields=diagnostic.get("missing_fields"),
        )

    def _check_diagnostic(self):
        diagnostic = self.last_diagnostic or {}
        code = diagnostic.get("failure_code")
        if code:
            raise ProviderFailure(
                code, stage=diagnostic.get("stage"), status_code=diagnostic.get("http_status"),
                retry_after=diagnostic.get("retry_after"), content_type=diagnostic.get("content_type"),
                response_bytes=diagnostic.get("response_bytes"), missing_fields=diagnostic.get("missing_fields"),
            )

    def client(self):
        if self._client is None:
            try:
                import requests
                from flights.providers.frontier.client import FrontierProvider, USER_AGENT
            except Exception:
                self.last_diagnostic = {"stage": "sdk_initialization", "failure_code": "sdk_initialization"}
                raise ProviderFailure("sdk_initialization") from None

            adapter = self

            class DiagnosticSession(requests.Session):
                def request(self, method, url, *args, **kwargs):
                    stage = adapter._stage(url, kwargs.get("json"))
                    try:
                        response = super().request(method, url, *args, **kwargs)
                    except Exception as exc:
                        code = classify_failure(exc).code
                        adapter.last_diagnostic = {"stage": stage, "http_status": None,
                                                   "retry_after": None, "missing_fields": [],
                                                   "failure_code": code}
                        raise
                    adapter._record_response(response, stage, kwargs.get("json", {}).get("operationName")
                                             if isinstance(kwargs.get("json"), dict) else None)
                    return response

            class DiagnosticFrontierProvider(FrontierProvider):
                def __init__(self, **kwargs):
                    self._farewander_local = threading.local()
                    super().__init__(**kwargs)

                def _session(self):
                    session = getattr(self._farewander_local, "session", None)
                    if session is None:
                        session = DiagnosticSession()
                        session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
                        self._farewander_local.session = session
                    return session

            try:
                self._client = DiagnosticFrontierProvider(timeout=10, request_delay=0.1, max_retries=2)
                self._check_diagnostic()
            except Exception as exc:
                raise self._failure(exc) from None
        return self._client

    def _route_days(self, query: Search, outbound: list[tuple[str, str]]):
        pairs = []
        pairs.extend((o, d, query.start_date, query.end_date) for o, d in outbound)
        if query.trip_type != "one_way":
            ret_end = query.return_end_date or query.end_date
            inbound = [(d, o) for o, d in outbound]
            if query.alternate_returns:
                from .models import alternate_airports

                inbound.extend((nearby, o) for o, d in outbound for nearby in alternate_airports(d))
            pairs.extend((o, d, query.start_date, ret_end) for o, d in inbound)
        # Keep deterministic ordering; user-selected origins/destinations bound
        # the route scan, and the provider pool shares identical query scopes.
        unique, seen = [], set()
        for pair in pairs:
            if pair not in seen:
                seen.add(pair)
                unique.append(pair)
        return unique

    def _operations(self, query, outbound):
        operations = []
        for origin, destination, begin, end in self._route_days(query, outbound):
            cursor = begin
            windows = []
            while cursor <= end:
                window_end = min(cursor + timedelta(days=6), end)
                windows.append((cursor, window_end))
                cursor = window_end + timedelta(days=1)
            for window in windows:
                operations.append(("calendar", origin, destination, *window))
            cursor = begin
            while cursor <= end:
                operations.append(("flight", origin, destination, cursor, cursor))
                cursor += timedelta(days=1)
        return operations

    @staticmethod
    def discovered_limit():
        try:
            return max(1, min(12, int(os.getenv("FRONTIER_SDK_MAX_DISCOVERED_AIRPORTS", "6"))))
        except ValueError:
            return 6

    def request_budget(self, query: Search) -> int:
        # Discovery is only performed when a user explicitly leaves one side
        # open. Estimate the bounded route list without making upstream calls.
        discovered = self.discovered_limit()
        origin_count = len(query.origins) or discovered
        destination_count = len(query.destinations) or discovered
        days = (query.end_date - query.start_date).days + 1
        windows = (days + 6) // 7
        route_count = origin_count * destination_count
        legs = 2 if query.trip_type != "one_way" else 1
        extra_legs = 3 if query.alternate_returns else 0
        planned = min((route_count * (legs + extra_legs) * (days + windows)), self.max_operations)
        discovery_calls = (1 if not query.origins else 0) + (len(query.origins) if not query.destinations else 0)
        # Two calls per operation allow the SDK's bounded retry. Two more cover
        # public config/token bootstrap. Route discovery itself is also budgeted.
        return planned * 2 + discovery_calls * 2 + (2 if planned or discovery_calls else 0)

    def discover_routes(self, client, query: Search) -> list[tuple[str, str]]:
        limit = self.discovered_limit()
        try:
            origins = list(query.origins)
            if not origins:
                rows = client.origins()
                self._check_diagnostic()
                origins = sorted({str(row.code).upper() for row in rows if row.code})[:limit]
            if query.destinations:
                return [(origin, destination) for origin in origins for destination in query.destinations]
            routes = []
            for origin in origins:
                rows = client.destinations(origin)
                self._check_diagnostic()
                destinations = sorted({str(row.code).upper() for row in rows if row.code})
                routes.extend((origin, destination) for destination in destinations[:limit])
            return routes
        except Exception as exc:
            raise self._failure(exc) from None

    def selected_operations(self, operations: list, cycle: int | None = None) -> list:
        count = min(len(operations), self.max_operations)
        if count == len(operations):
            return operations
        try:
            interval = max(3600, min(86400, int(os.getenv("FRONTIER_SDK_SCAN_INTERVAL_SECONDS", "43200"))))
        except ValueError:
            interval = 43200
        bucket = int(time.time()) // interval if cycle is None else cycle
        start = (bucket * count) % len(operations)
        return (operations[start:] + operations[:start])[:count]

    def search(self, query: Search) -> list[Quote]:
        open_routes = not query.origins or not query.destinations
        routes = ([(origin, destination) for origin in query.origins for destination in query.destinations]
                  if not open_routes else [])
        operations = self._operations(query, routes) if routes else []
        selected = self.selected_operations(operations)
        self.last_partial = len(selected) < len(operations)
        self.last_operation_count = 0
        if not selected and not open_routes:
            return []
        client = self.client()
        if open_routes:
            routes = self.discover_routes(client, query)
        if not routes:
            return []
        operations = self._operations(query, routes)
        selected = self.selected_operations(operations)
        self.last_partial = len(selected) < len(operations)
        self.last_operation_count = 0
        days: dict[tuple[str, str, str], Any] = {}
        flights: list[tuple[str, str, date, Any]] = []
        for kind, origin, destination, begin, end in selected:
            try:
                self.last_operation_count += 1
                if kind == "calendar":
                    for row in client.lowfare_window(origin, destination, begin, end):
                        days[(origin, destination, str(row.date)[:10])] = row
                    self._check_diagnostic()
                else:
                    rows = client.flights(origin, destination, begin.isoformat(), adults=query.party)
                    self._check_diagnostic()
                    flights.extend((origin, destination, begin, row) for row in rows)
            except Exception as exc:
                raise self._failure(exc) from None
        observed = datetime.now().astimezone()
        quotes = []
        for origin, destination, travel_date, row in flights:
            try:
                segment = Segment(
                    origin=origin,
                    destination=destination,
                    departure=aware_datetime(row.depart_time, origin),
                    arrival=aware_datetime(row.arrive_time, destination),
                    flight_number=str(row.flight_number),
                    base_cents=0,
                )
            except ProviderFailure:
                raise
            except Exception:
                raise ProviderFailure("parse_error") from None
            common = {
                # The SDK requests fares for this party size but does not expose
                # seat inventory. Capacity here means the quote was requested for
                # the whole party, not that seats are held or bookable.
                "segments": [segment], "capacity": query.party, "stops": int(row.stops or 0),
                "source": self.name, "confidence": self.confidence, "observed_at": observed,
                "return_status": ReturnStatus.UNKNOWN, "currency": str(row.currency or "USD").upper(),
                "conditions": "Unofficial provider observation; recheck Frontier. Fees may be incomplete. Not a booking.",
            }
            for tier, value, mode in (
                ("standard", row.standard_fare, "paid"),
                ("discounted", row.discounted_fare, "paid"),
                ("go_wild", row.saver_fare, "pass"),
            ):
                amount = cents(value)
                if amount is None:
                    continue
                quotes.append(Quote(
                    id=f"{origin}-{destination}-{travel_date}-{row.flight_number}-{tier}",
                    fare_mode=mode, fare_tier=tier, reported_total_cents=amount,
                    price_basis="per_person", **common,
                ))
            miles = row.miles
            if miles is not None:
                day = days.get((origin, destination, travel_date.isoformat()))
                fees = cents(day.miles_fees) if day is not None else None
                quotes.append(Quote(
                    id=f"{origin}-{destination}-{travel_date}-{row.flight_number}-award",
                    fare_mode="award", fare_tier="award", miles=max(0, int(miles)),
                    miles_fees_cents=fees, reported_total_cents=fees,
                    price_basis="per_person", **common,
                ))
        return quotes


def classify_failure(exc: Exception) -> ProviderFailure:
    chain, seen = [], set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    text = " ".join(f"{type(item).__name__} {item}" for item in chain).lower()
    if re.search(r"http\s+(403|406)\b", text):
        return ProviderFailure("access_blocked")
    if re.search(r"http\s+401\b", text) or "authtoken" in text or "authentication" in text:
        return ProviderFailure("authentication")
    if re.search(r"http\s+429\b", text) or "rate limit" in text:
        return ProviderFailure("rate_limited")
    if re.search(r"http\s+5\d\d\b", text):
        return ProviderFailure("upstream_server_failure")
    if "timeout" in text or "timed out" in text:
        return ProviderFailure("timeout")
    if any(term in text for term in ("sslerror", "certificate verify failed", "tls handshake")):
        return ProviderFailure("tls_failure")
    if any(term in text for term in (
        "nameresolutionerror", "getaddrinfo failed", "name or service not known",
        "temporary failure in name resolution",
    )):
        return ProviderFailure("dns_failure")
    if any(isinstance(item, (ImportError, ModuleNotFoundError)) for item in chain):
        return ProviderFailure("sdk_initialization")
    if any(type(item).__name__ == "AuthError" for item in chain):
        return ProviderFailure("authentication")
    if "unknown provider" in text or any(type(item).__name__ == "FlightsError" for item in chain):
        return ProviderFailure("sdk_initialization")
    if any(isinstance(item, (ConnectionError, OSError)) for item in chain):
        return ProviderFailure("network_error")
    if "json" in text or "parse" in text or "schema" in text:
        return ProviderFailure("parse_error")
    return ProviderFailure("upstream_error")
