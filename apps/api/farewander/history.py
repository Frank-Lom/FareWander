"""Persist quote state and transitions for completed saved-search scans."""
import hashlib
import os
from datetime import timedelta

from sqlalchemy import delete, func, select

from .provider_pool import ProviderPool
from .storage import FareChange, FareObservation


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def scope_key(query):
    return digest(ProviderPool.coverage(query))


def record_observation(db, query, observation):
    scope = scope_key(query)
    seen = observation.fetched_at
    previous = {row.id: row for row in db.scalars(select(FareObservation).where(
        FareObservation.scope == scope, FareObservation.source == observation.source))}
    quotes = {digest(f"{scope}:{observation.source}:{quote.id}"): quote
              for quote in observation.quotes if quote.capacity >= query.party}
    for ident, quote in quotes.items():
        row = previous.pop(ident, None)
        total = quote.total
        total = total * query.party if total is not None else None
        if row is None:
            first, last = quote.segments[0], quote.segments[-1]
            db.add(FareObservation(id=ident, scope=scope, source=observation.source,
                                   demo=quote.confidence == "demo",
                                   label=f"{first.origin}–{last.destination} {first.departure.isoformat()}",
                                   fare_mode=quote.fare_mode, party=query.party, current_cents=total,
                                   available=True, first_seen=seen, last_seen=seen, checked_at=seen))
        elif row.checked_at < seen:
            if not row.available or row.current_cents != total:
                change(db, row, seen, total, True)
            row.current_cents, row.last_seen, row.checked_at, row.available = total, seen, seen, True
    # Never infer absence from failed, rate-limited or explicitly partial feeds.
    if observation.complete:
        for row in previous.values():
            if row.checked_at >= seen:
                continue
            if row.available:
                change(db, row, seen, None, False)
                row.current_cents, row.available = None, False
            row.checked_at = seen
    db.commit()


def change(db, row, seen, price, available):
    db.add(FareChange(id=digest(f"{row.id}:{seen}"), scope=row.scope, observation_id=row.id,
                      changed_at=seen, label=row.label, source=row.source, demo=row.demo,
                      old_cents=row.current_cents, new_cents=price, available=available))


def trim_history(db, now, days_override=None):
    days = min(90, max(1, int(days_override or os.getenv("FARE_HISTORY_DAYS", "30"))))
    cutoff = (now - timedelta(days=days)).isoformat()
    for table, timestamp, maximum in ((FareObservation, FareObservation.checked_at, 20000),
                                       (FareChange, FareChange.changed_at, 40000)):
        db.execute(delete(table).where(timestamp < cutoff))
        count = db.scalar(select(func.count()).select_from(table))
        if count > maximum:
            oldest = select(table.id).order_by(timestamp, table.id).limit(count - maximum)
            db.execute(delete(table).where(table.id.in_(oldest)).execution_options(synchronize_session=False))
    db.commit()


def history_for(db, query):
    scope = scope_key(query)
    states = db.scalars(select(FareObservation).where(FareObservation.scope == scope)
                        .order_by(FareObservation.last_seen.desc(), FareObservation.id).limit(30))
    changes = db.scalars(select(FareChange).where(FareChange.scope == scope)
                         .order_by(FareChange.changed_at.desc(), FareChange.id).limit(30))
    return {
        "observations": [{name: getattr(row, name) for name in (
            "label", "source", "demo", "fare_mode", "party", "current_cents", "available",
            "first_seen", "last_seen", "checked_at")} for row in states],
        "changes": [{name: getattr(row, name) for name in (
            "label", "source", "demo", "changed_at", "old_cents", "new_cents", "available")} for row in changes],
    }
