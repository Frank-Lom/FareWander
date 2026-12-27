"""Demo outbox only. No webhook secrets, network transport or actual notifications."""
import hashlib
from datetime import UTC, datetime
from zoneinfo import ZoneInfo
from sqlalchemy import select
from .models import AlertRule, Trip, WishInput
from .storage import AlertEvent, Wish


def is_quiet(rule: AlertRule, now: datetime):
    hour = now.astimezone(ZoneInfo(rule.timezone)).hour
    a, b = rule.quiet_start, rule.quiet_end
    return False if a == b else a <= hour < b if a < b else hour >= a or hour < b


def preview(trip: Trip):
    return {"demo": True, "delivery": "preview_only", "source": "fixture", "party": trip.party,
            "origin": trip.outbound.segments[0].origin,
            "destination": trip.outbound.segments[-1].destination,
            "outbound_at": trip.outbound.segments[0].departure.isoformat(),
            "return_at": trip.inbound.segments[0].departure.isoformat() if trip.inbound else None,
            "return_status": trip.return_status, "indicative_total_cents": trip.total_cents,
            "fees": "Synthetic mandatory fees; optional baggage/seat fees unknown",
            "observed_at": trip.outbound.observed_at.isoformat(), "bookable": False,
            "official_information_url": "https://www.flyfrontier.com/deals/gowild-pass/",
            "message": "DEMO — not a live fare or reservation. Nothing has been sent."}


def enqueue(db, wish: Wish, trip: Trip, now: datetime):
    rule = WishInput.model_validate(wish.payload).alerts
    if not rule.enabled or is_quiet(rule, now) or trip.total_cents is None:
        return False
    trip_key = trip.id
    previous = db.scalars(select(AlertEvent).where(AlertEvent.wish_id == wish.id,
                                                  AlertEvent.trip_key == trip_key).order_by(AlertEvent.created_at.desc())).first()
    if previous and (trip.total_cents >= previous.total_cents or previous.total_cents - trip.total_cents < rule.minimum_drop_cents):
        return False
    ident = hashlib.sha256(f"{wish.id}:{trip_key}:{trip.total_cents}".encode()).hexdigest()
    if db.get(AlertEvent, ident):
        return False
    db.add(AlertEvent(id=ident, wish_id=wish.id, trip_key=trip_key, total_cents=trip.total_cents,
                      payload=preview(trip), created_at=now.astimezone(UTC).isoformat()))
    db.commit()
    return True
