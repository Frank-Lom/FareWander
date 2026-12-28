"""Normalize user-supplied records shaped like the pinned `flights` models."""
import hashlib
import json
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .models import Model


class FareModelInput(Model):
    record_kind: Literal["day_fare", "flight"]
    provider: str = Field(min_length=1, max_length=80)
    origin: str = Field(min_length=3, max_length=3)
    destination: str = Field(min_length=3, max_length=3)
    date: datetime | str
    standard_fare: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    discounted_fare: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    saver_fare: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    miles: int | None = Field(default=None, ge=0)
    miles_fees: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    party_size: int = Field(default=1, ge=1, le=9)
    price_basis: Literal["per_person", "party_total"] = "per_person"
    miles_basis: Literal["per_person", "party_total"] = "per_person"
    fees_basis: Literal["per_person", "party_total"] = "per_person"
    flight_number: str | None = Field(default=None, max_length=20)
    depart_time: datetime | None = None
    arrive_time: datetime | None = None
    stops: int = Field(default=0, ge=0, le=3)
    observed_at: datetime | None = None
    source_note: str | None = Field(default=None, max_length=240)

    @field_validator("origin", "destination")
    @classmethod
    def airport_code(cls, value):
        value = value.upper()
        if not value.isascii() or not value.isalpha():
            raise ValueError("Use an IATA airport code")
        return value

    @field_validator("currency")
    @classmethod
    def currency_code(cls, value):
        value = value.upper()
        if not value.isascii() or not value.isalpha():
            raise ValueError("Use a three-letter currency code")
        return value

    @field_validator("date")
    @classmethod
    def date_only(cls, value):
        if isinstance(value, datetime):
            return value.date().isoformat()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Use YYYY-MM-DD")
        datetime.strptime(value, "%Y-%m-%d")
        return value

    @field_validator("depart_time", "arrive_time", "observed_at")
    @classmethod
    def timezone_required(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("Flight and observation times must include a timezone")
        return value

    @model_validator(mode="after")
    def complete_fare_and_itinerary(self):
        if self.origin == self.destination:
            raise ValueError("Origin and destination must differ")
        if all(value is None for value in (self.standard_fare, self.discounted_fare,
                                           self.saver_fare, self.miles)):
            raise ValueError("At least one cash fare or award mileage value is required")
        if self.record_kind == "flight":
            if not self.flight_number or not self.depart_time or not self.arrive_time:
                raise ValueError("Flight records require number, departure and arrival times")
            if self.arrive_time <= self.depart_time:
                raise ValueError("Arrival must follow departure")
        elif any((self.flight_number, self.depart_time, self.arrive_time, self.stops)):
            raise ValueError("Daily fare records cannot claim flight-level details")
        return self


def _cents(value):
    if value is None:
        return None
    try:
        return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        raise ValueError("Fare amount is invalid") from None


def normalize_fare_model(payload: FareModelInput) -> dict:
    """Map DayFare / Flight-shaped values without claiming provider verification."""
    provider = payload.provider.strip()
    frontier = provider.casefold() in {"frontier", "frontier airlines", "f9"}
    cash = {}
    for tier, value in (("standard", payload.standard_fare),
                        ("discounted", payload.discounted_fare),
                        ("go_wild" if frontier else "saver", payload.saver_fare)):
        amount = _cents(value)
        if amount is not None:
            cash[tier] = {"reported_cents": amount, "basis": payload.price_basis,
                          "party_total_cents": amount * payload.party_size
                          if payload.price_basis == "per_person" else amount}
    award_fees = _cents(payload.miles_fees)
    award = None if payload.miles is None else {
        "miles": payload.miles,
        "miles_basis": payload.miles_basis,
        "party_miles": payload.miles * payload.party_size
        if payload.miles_basis == "per_person" else payload.miles,
        "cash_fees_cents": award_fees,
        "fees_basis": payload.fees_basis,
        "party_cash_fees_cents": (award_fees * payload.party_size
                                   if award_fees is not None and payload.fees_basis == "per_person"
                                   else award_fees),
    }
    leg = None
    if payload.record_kind == "flight":
        leg = {"flight_number": payload.flight_number, "origin": payload.origin,
               "destination": payload.destination, "departure": payload.depart_time.astimezone(UTC).isoformat(),
               "arrival": payload.arrive_time.astimezone(UTC).isoformat(), "stops": payload.stops}
    identity = hashlib.sha256(json.dumps({
        "provider": provider.casefold(), "origin": payload.origin, "destination": payload.destination,
        "date": payload.date, "record_kind": payload.record_kind,
        "flight_number": payload.flight_number, "departure": leg["departure"] if leg else None,
        "arrival": leg["arrival"] if leg else None,
    }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {
        "trip_identity": identity, "record_kind": payload.record_kind,
        "origin": payload.origin, "destination": payload.destination, "date": payload.date,
        "segment": leg, "stops": payload.stops if leg else None,
        "currency": payload.currency, "party_size": payload.party_size,
        "cash_fares": cash, "award": award,
        "claimed_provider": provider,
        "source": "user_submitted", "provenance": "user_submitted",
        "provider_verified": False, "inventory_confirmed": False, "bookable": False,
        "observed_at": payload.observed_at.astimezone(UTC).isoformat() if payload.observed_at else None,
        "source_note": payload.source_note,
    }


def import_hash(normalized):
    return hashlib.sha256(json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
