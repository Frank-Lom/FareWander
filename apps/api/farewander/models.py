from datetime import UTC, date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from enum import StrEnum
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .airport_catalog import AIRPORT_CATALOG


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Airport(Model):
    code: str
    city: str
    timezone: str


AIRPORTS = [
    Airport(code=c, city=n, timezone=z) for c, n, z in [
        ("DFW", "Dallas–Fort Worth", "America/Chicago"),
        ("LAS", "Las Vegas", "America/Los_Angeles"),
        ("DTW", "Detroit", "America/Detroit"),
        ("SRQ", "Sarasota", "America/New_York"),
        ("TPA", "Tampa", "America/New_York"),
        ("JFK", "New York · JFK", "America/New_York"),
        ("LGA", "New York · LaGuardia", "America/New_York"),
        ("EWR", "Newark", "America/New_York"),
        ("DEN", "Denver", "America/Denver"),
        ("PHX", "Phoenix", "America/Phoenix"),
        ("MCO", "Orlando", "America/New_York"),
    ]
]
_known_airports = {airport.code for airport in AIRPORTS}
AIRPORTS.extend(Airport(code=code, city=city, timezone=timezone)
                for code, city, timezone in AIRPORT_CATALOG if code not in _known_airports)
ZONES = {a.code: a.timezone for a in AIRPORTS}
REGIONAL_AIRPORTS = (frozenset({"JFK", "LGA", "EWR"}), frozenset({"SRQ", "TPA"}))


def alternate_airports(code):
    return next((group - {code} for group in REGIONAL_AIRPORTS if code in group), frozenset())



class ReturnStatus(StrEnum):
    OBSERVED = "confirmed_eligible_fare_observed"
    ELIGIBLE = "eligible_not_booked"
    WINDOW = "not_yet_in_booking_window"
    MISSING = "not_found"
    UNKNOWN = "unknown"


class Segment(Model):
    origin: str
    destination: str
    departure: datetime
    arrival: datetime
    flight_number: str
    operating_carrier: str | None = None
    base_cents: int = Field(ge=0)
    taxes_cents: int | None = Field(default=None, ge=0)
    mandatory_fees_cents: int | None = Field(default=None, ge=0)
    baggage_cents: int | None = Field(default=None, ge=0)

    @field_validator("departure", "arrival")
    @classmethod
    def utc_time(cls, value):
        if value.tzinfo is None:
            raise ValueError("Flight times must include UTC offsets")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def chronological(self):
        if self.departure.tzinfo is None or self.arrival.tzinfo is None:
            raise ValueError("Flight times must include UTC offsets")
        if self.arrival <= self.departure:
            raise ValueError("Arrival must follow departure")
        return self

    @property
    def total(self):
        if self.taxes_cents is None or self.mandatory_fees_cents is None:
            return None
        return self.base_cents + self.taxes_cents + self.mandatory_fees_cents


class Quote(Model):
    id: str
    segments: list[Segment] = Field(min_length=1, max_length=4)
    fare_mode: Literal["pass", "paid", "award"]
    fare_tier: Literal["go_wild", "standard", "discounted", "saver", "award"] | None = None
    reported_total_cents: int | None = Field(default=None, ge=0)
    miles: int | None = Field(default=None, ge=0)
    miles_fees_cents: int | None = Field(default=None, ge=0)
    stops: int | None = Field(default=None, ge=0, le=3)
    price_basis: Literal["per_person", "party_total", "unknown"] = "per_person"
    capacity: int = Field(ge=0)
    remaining_seats: int | None = Field(default=None, ge=0)
    inventory_status: Literal["reported_sufficient", "reported_insufficient", "unknown", "not_applicable"] = "not_applicable"
    booking_url: str | None = None
    return_status: ReturnStatus = ReturnStatus.ELIGIBLE
    source: str = "fixture"
    confidence: Literal["demo", "provider_observed", "user_submitted", "verified", "unverified"] = "demo"
    observed_at: datetime
    currency: Literal["USD"] = "USD"
    conditions: str = "Synthetic example. Not bookable. Bags and seats unknown. Each pass traveler needs a pass."

    @model_validator(mode="after")
    def valid_connection(self):
        for first, second in zip(self.segments, self.segments[1:]):
            if first.destination != second.origin or second.departure <= first.arrival:
                raise ValueError("Invalid connection")
        return self

    @property
    def total(self):
        if self.reported_total_cents is not None:
            if self.price_basis == "unknown":
                return None
            if self.price_basis == "party_total":
                return int((Decimal(self.reported_total_cents) / Decimal(self.capacity)).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP)) if self.capacity else None
            return self.reported_total_cents
        totals = [s.total for s in self.segments]
        return None if None in totals else sum(totals)


class Search(Model):
    origins: list[str] = Field(default=["DFW"], max_length=8)
    destinations: list[str] = Field(default=["LAS", "DTW", "SRQ", "JFK", "LGA", "EWR"], max_length=12)
    start_date: date = date(2027, 1, 15)
    end_date: date = date(2027, 1, 18)
    return_end_date: date | None = None
    alternate_returns: bool = False
    return_fare: Literal["any", "pass", "paid", "award"] = "any"
    party: int = Field(default=2, ge=1, le=9)
    trip_type: Literal["round_trip", "one_way", "same_day"] = "round_trip"
    fare_mode: Literal["pass", "paid", "award", "mixed"] = "mixed"
    min_stay_hours: float = Field(default=3, ge=0, le=2160)
    max_stay_hours: float | None = Field(default=None, ge=0, le=2160)
    max_stops: int = Field(default=1, ge=0, le=3)
    min_layover_minutes: int = Field(default=45, ge=0, le=1440)
    max_layover_minutes: int = Field(default=360, ge=0, le=1440)
    max_total_cents: int | None = Field(default=None, ge=0, le=10000000)
    departure_after: time = time(0)
    departure_before: time = time(23, 59)
    arrival_after: time = time(0)
    arrival_before: time = time(23, 59)
    return_after: time = time(0)
    return_before: time = time(23, 59)
    return_arrival_after: time = time(0)
    return_arrival_before: time = time(23, 59)
    sort: Literal["price", "stay", "longest", "travel"] = "price"

    @field_validator("origins", "destinations")
    @classmethod
    def airports(cls, values):
        values = sorted(set(v.strip().upper() for v in values))
        if any(len(v) != 3 or not v.isascii() or not v.isalpha() for v in values):
            raise ValueError("Use three-letter airport codes")
        return values

    @model_validator(mode="after")
    def bounds(self):
        if not 0 <= (self.end_date - self.start_date).days <= 31:
            raise ValueError("Search window must be 0–31 days")
        if not self.origins and (self.trip_type != "one_way" or not self.destinations):
            raise ValueError("Choose a departure airport, or an arrival airport for inbound one-way search")
        if self.return_end_date is not None and not (self.end_date <= self.return_end_date and (self.return_end_date - self.start_date).days <= 62):
            raise ValueError("Return date must be on or after the last departure and within 62 days of the first")
        if self.return_fare != "any" and self.fare_mode not in ("mixed", self.return_fare):
            raise ValueError("Return fare conflicts with the selected fare mix")
        if self.max_stay_hours is not None and self.max_stay_hours < self.min_stay_hours:
            raise ValueError("Maximum stay must be at least minimum stay")
        if self.min_layover_minutes > self.max_layover_minutes:
            raise ValueError("Invalid layover bounds")
        for a, b in [(self.departure_after, self.departure_before), (self.arrival_after, self.arrival_before),
                     (self.return_after, self.return_before),
                     (self.return_arrival_after, self.return_arrival_before)]:
            if a > b or a.tzinfo or b.tzinfo:
                raise ValueError("Use ordered local departure-time bounds")
        return self


class AccountPreferences(Model):
    home_origin: str | None = None
    nearby_origins: list[str] = Field(default_factory=list, max_length=7)
    favorite_destinations: list[str] = Field(default_factory=list, max_length=12)
    party_size: int = Field(default=2, ge=1, le=9)
    gowild_pass: bool = False

    @field_validator("home_origin")
    @classmethod
    def airport_code(cls, value):
        if value is None:
            return None
        value = value.strip().upper()
        if len(value) != 3 or not value.isascii() or not value.isalpha():
            raise ValueError("Use a three-letter airport code")
        return value

    @field_validator("nearby_origins", "favorite_destinations")
    @classmethod
    def airport_codes(cls, values):
        result = [value.strip().upper() for value in values]
        if any(len(value) != 3 or not value.isascii() or not value.isalpha() for value in result):
            raise ValueError("Use three-letter airport codes")
        return list(dict.fromkeys(result))

    @model_validator(mode="after")
    def distinct_origins(self):
        if self.home_origin is not None and self.home_origin in self.nearby_origins:
            raise ValueError("Nearby airports must not include the home airport")
        return self


class Trip(Model):
    id: str
    outbound: Quote
    inbound: Quote | None
    party: int
    fare_mode: Literal["pass", "paid", "award", "mixed"]
    return_status: ReturnStatus
    stay_hours: float | None
    per_person_cents: int | None
    total_cents: int | None
    outbound_party_cents: int | None
    award_miles_per_person: int | None = None
    award_miles_party: int | None = None
    source: str = "fixture"
    confidence: Literal["demo", "provider_observed", "user_submitted", "verified", "unverified"] = "demo"
    currency: Literal["USD"] = "USD"
    demo: bool = True
    bookable: Literal[False] = False
    booking_url: str | None = None
    alternate_return: bool = False
    baggage_included: None = None


class AlertRule(Model):
    enabled: bool = False
    discord: bool = False
    email: bool = False
    browser_push: bool = False
    timezone: str = "America/Chicago"
    quiet_start: int = Field(default=22, ge=0, le=23)
    quiet_end: int = Field(default=8, ge=0, le=23)
    minimum_drop_cents: int = Field(default=0, ge=0)
    discord_webhook_ids: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("timezone")
    @classmethod
    def timezone_valid(cls, value):
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError:
            raise ValueError("Unknown IANA timezone") from None
        return value

    @field_validator("discord_webhook_ids")
    @classmethod
    def distinct_webhooks(cls, values):
        if len(values) != len(set(values)) or any(not value.isalnum() or len(value) > 64 for value in values):
            raise ValueError("Discord webhook selections must be distinct valid IDs")
        return values


class WishInput(Model):
    name: str = Field(max_length=80)
    search: Search
    alerts: AlertRule = Field(default_factory=AlertRule)
    watch_mode: Literal["fixed", "rolling"] = "fixed"
    rolling_days: int = Field(default=14, ge=1, le=31)


class SearchResponse(Model):
    demo: bool = True
    bookable: Literal[False] = False
    source: str = "fixture"
    retrieved_at: datetime
    cache_ttl_seconds: int
    total_matches: int
    truncated: bool
    trips: list[Trip]
    notice: str
    cache: Literal["hit", "miss"]
    cache_backend: str
    provider_status: list[dict] = Field(default_factory=list)
    unavailable_sources: list[str] = Field(default_factory=list)
    calendar: list[dict] = Field(default_factory=list)
